"""LLM access through any OpenAI-compatible API (Groq, OpenAI, Ollama, or an AWS Bedrock gateway).

Every call returns a Pydantic model. Invalid JSON, schema errors and failed domain checks are sent back to the
model and retried, so a malformed answer fails fast instead of corrupting later steps.

The API key is only ever sent in the Authorization header. It is never printed, logged or written to a run folder,
and provider error bodies are never echoed or stored (they can contain account details).

When the provider rejects a request (429 or 5xx), only the HTTP status and the rate-limit headers are recorded in
`LLM.provider_errors`, so a run shows whether it hit a per-minute or a longer (e.g. daily) cap. `rpm` spaces requests
out so a long run stays under a per-minute limit instead of retrying. `max_wait` honours a provider's retry-after up
to that many seconds and fails at once when it asks for longer (e.g. a daily cap), instead of retrying uselessly.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import TypeVar

import httpx
from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

RETRYABLE_STATUS = {429, 500, 502, 503, 504}
# the only response headers ever recorded: limits and reset times, never anything that identifies the account
RATE_LIMIT_HEADERS = ("retry-after", "x-ratelimit-limit-requests", "x-ratelimit-remaining-requests",
                      "x-ratelimit-reset-requests", "x-ratelimit-limit-tokens", "x-ratelimit-remaining-tokens",
                      "x-ratelimit-reset-tokens")


class LLMError(RuntimeError):
    pass


class ProviderError(LLMError):
    """The provider gave no answer after every retry (HTTP error, unreachable, malformed response).
    Unlike an invalid model answer, this says nothing about the requirement: the run is incomplete."""


def rate_limit_record(resp: httpx.Response, agent: str, attempt: int, final: bool) -> dict:
    """Status and rate-limit headers of a rejected request. The body is never read."""
    headers = {h: resp.headers[h][:64] for h in RATE_LIMIT_HEADERS if h in resp.headers}
    try:
        retry_after: float | None = float(headers["retry-after"])
    except (KeyError, ValueError):
        retry_after = None
    # a per-minute window resets within 60 s; a longer wait means an hourly or daily cap
    window = None if retry_after is None else ("per-minute" if retry_after <= 60 else "longer than a minute (daily or hourly)")
    return {"agent": agent, "status": resp.status_code, "attempt": attempt + 1, "final": final,
            "retry_after_s": retry_after, "window": window, "headers": headers}


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    retries: int = 0  # answers rejected by schema or domain checks and asked again
    http_retries: int = 0  # rate limits / provider errors retried
    provider_failures: int = 0  # calls that got no answer from the provider after every retry
    throttled_seconds: float = 0.0  # time spent waiting to stay under --rpm
    by_agent: dict[str, dict] = field(default_factory=dict)

    def _counters(self) -> dict:
        return {k: v for k, v in asdict(self).items() if k != "by_agent"}

    def add_delta(self, agent: str, before: dict) -> None:
        now = self._counters()
        slot = self.by_agent.setdefault(agent, {k: 0 for k in now})
        for k, v in now.items():
            slot[k] = round(slot[k] + v - before[k], 3) if isinstance(v, float) else slot[k] + v - before[k]

    def to_dict(self) -> dict:
        d = asdict(self)
        d["seconds"] = round(d["seconds"], 3)
        d["throttled_seconds"] = round(d["throttled_seconds"], 3)
        return d

    def merge(self, other: Usage) -> None:
        """Add another run's usage (e.g. one eval suite) to this total."""
        for k, v in other._counters().items():
            setattr(self, k, getattr(self, k) + v)
        for agent, counters in other.by_agent.items():
            slot = self.by_agent.setdefault(agent, {k: 0 for k in counters})
            for k, v in counters.items():
                slot[k] = slot.get(k, 0) + v


@dataclass
class LLM:
    base_url: str
    api_key: str = field(repr=False)
    model: str
    temperature: float = 0.1
    timeout: float = 120.0
    max_http_retries: int = 3
    usage: Usage = field(default_factory=Usage)
    transport: httpx.BaseTransport | None = field(default=None, repr=False)
    sleep: Callable[[float], None] = field(default=time.sleep, repr=False)
    rpm: float | None = None  # at most this many requests per minute (None: no spacing)
    max_wait: float | None = None  # honour retry-after up to this many seconds; None: wait at most 30 s and retry
    clock: Callable[[], float] = field(default=time.monotonic, repr=False)
    provider_errors: list[dict] = field(default_factory=list, repr=False)
    _next_request: float = field(default=0.0, repr=False)
    _agent: str = field(default="llm", repr=False)

    def _throttle(self) -> None:
        """Space requests 60/rpm seconds apart; retries count too, because the provider counts them."""
        if not self.rpm:
            return
        now = self.clock()
        wait = self._next_request - now
        if wait > 0:
            self.sleep(wait)
            self.usage.throttled_seconds += wait
        self._next_request = max(now, self._next_request) + 60.0 / self.rpm

    @classmethod
    def from_env(cls) -> LLM:
        key = os.environ.get("LLM_API_KEY", "")
        if not key:
            raise LLMError("LLM_API_KEY is not set. Copy .env.example to .env and add your key (never paste it in chat).")
        return cls(
            # `or`: an empty variable (e.g. an unset GitHub Actions var) falls back to the default
            base_url=(os.environ.get("LLM_BASE_URL") or "https://api.groq.com/openai/v1").rstrip("/"),
            api_key=key,
            model=os.environ.get("LLM_MODEL") or "openai/gpt-oss-120b",
        )

    def raw(self, system: str, user: str, temperature: float | None = None) -> str:
        payload = {
            "model": self.model,
            "temperature": self.temperature if temperature is None else temperature,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        with httpx.Client(transport=self.transport, timeout=self.timeout) as client:
            for attempt in range(self.max_http_retries + 1):
                self._throttle()
                start = time.perf_counter()
                try:
                    resp = client.post(f"{self.base_url}/chat/completions",
                                       headers={"Authorization": f"Bearer {self.api_key}"}, json=payload)
                except httpx.TransportError as e:
                    self.usage.seconds += time.perf_counter() - start
                    if attempt < self.max_http_retries:
                        self.usage.http_retries += 1
                        self.sleep(min(2 ** attempt, 30))
                        continue
                    self.usage.provider_failures += 1
                    self.provider_errors.append({"agent": self._agent, "status": None, "attempt": attempt + 1,
                                                 "final": True, "error": type(e).__name__})
                    raise ProviderError(f"Could not reach the LLM provider ({type(e).__name__})") from None
                self.usage.seconds += time.perf_counter() - start
                retry = resp.status_code in RETRYABLE_STATUS and attempt < self.max_http_retries
                wait = _retry_after(resp, attempt, self.max_wait) if retry else None
                if wait is None:  # not retryable, out of retries, or the provider asks for longer than max_wait
                    retry = False
                if resp.status_code >= 400:
                    self.provider_errors.append(rate_limit_record(resp, self._agent, attempt, final=not retry))
                if retry:
                    self.usage.http_retries += 1
                    self.sleep(wait)
                    continue
                if resp.status_code >= 400:
                    # never echo or store provider bodies: they can contain account details
                    self.usage.provider_failures += 1
                    raise ProviderError(f"LLM provider returned HTTP {resp.status_code}")
                break
        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            self.usage.provider_failures += 1
            raise ProviderError("LLM provider returned an unexpected response shape") from None
        self.usage.calls += 1
        u = data.get("usage") or {}
        self.usage.prompt_tokens += u.get("prompt_tokens", 0) or 0
        self.usage.completion_tokens += u.get("completion_tokens", 0) or 0
        return content or ""

    def structured(self, system: str, user: str, schema: type[T], retries: int = 2,
                   validate: Callable[[T], list[str]] | None = None, temperature: float | None = None,
                   agent: str = "llm") -> T:
        """Ask for JSON matching `schema`; retry with the error message when it does not validate.
        `validate` adds domain checks (e.g. evidence must point at code that was shown).
        Usage is attributed to `agent` so the cost of each agent is visible in the report."""
        before = self.usage._counters()
        self._agent = agent
        try:
            return self._structured(system, user, schema, retries, validate, temperature)
        finally:
            self.usage.add_delta(agent, before)

    def _structured(self, system, user, schema, retries, validate, temperature):
        schema_json = json.dumps(schema.model_json_schema())
        prompt = f"{user}\n\nRespond with a single JSON object that matches this JSON Schema:\n{schema_json}"
        last_error = ""
        for attempt in range(retries + 1):
            message = prompt if not last_error else f"{prompt}\n\nYour previous answer was rejected: {last_error}\nFix it and answer again."
            text = self.raw(system, message, temperature)
            try:
                result = schema.model_validate_json(_strip_fences(text))
            except ValidationError as e:
                last_error = f"invalid JSON for the schema: {[{'loc': x['loc'], 'msg': x['msg']} for x in e.errors()[:3]]}"
                self.usage.retries += attempt < retries
                continue
            problems = validate(result) if validate else []
            if not problems:
                return result
            last_error = "; ".join(problems)
            self.usage.retries += attempt < retries
        raise LLMError(f"Model output still invalid after {retries + 1} attempts: {last_error}")


def _retry_after(resp: httpx.Response, attempt: int, max_wait: float | None = None) -> float | None:
    """Seconds to wait before retrying, or None when the provider asks for longer than `max_wait` (do not retry)."""
    try:
        asked = float(resp.headers.get("retry-after", ""))
    except ValueError:
        return float(min(2 ** attempt, 30))
    if max_wait is None:
        return min(asked, 30.0)
    return asked if asked <= max_wait else None


def _strip_fences(text: str) -> str:
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        text = text.rsplit("```", 1)[0]
    return text.strip()


class FakeLLM(LLM):
    """Test double: `responder(system, user)` returns the raw JSON text the model would have returned.
    No network, no key. Records every prompt and temperature so tests can inspect them."""

    def __init__(self, responder: Callable[[str, str], str]):
        super().__init__(base_url="fake://", api_key="fake", model="fake")
        self.responder = responder
        self.prompts: list[str] = []
        self.systems: list[str] = []
        self.temperatures: list[float | None] = []

    def raw(self, system: str, user: str, temperature: float | None = None) -> str:
        self.prompts.append(user)
        self.systems.append(system)
        self.temperatures.append(temperature)
        try:
            content = self.responder(system, user)
        except ProviderError:  # a responder can simulate a provider that never answers
            self.usage.provider_failures += 1
            raise
        self.usage.calls += 1
        return content
