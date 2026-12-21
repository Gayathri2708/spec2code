"""LLM access through any OpenAI-compatible API (Groq, OpenAI, Ollama, or an AWS Bedrock gateway).

Every call returns a Pydantic model. Invalid JSON, schema errors and failed domain checks are sent back to the
model and retried, so a malformed answer fails fast instead of corrupting later steps.

The API key is only ever sent in the Authorization header. It is never printed, logged or written to a run folder,
and provider error bodies are never echoed (they can contain account details).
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


class LLMError(RuntimeError):
    pass


@dataclass
class Usage:
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    seconds: float = 0.0
    retries: int = 0  # answers rejected by schema or domain checks and asked again
    http_retries: int = 0  # rate limits / provider errors retried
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
        return d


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
                    raise LLMError(f"Could not reach the LLM provider ({type(e).__name__})") from None
                self.usage.seconds += time.perf_counter() - start
                if resp.status_code in RETRYABLE_STATUS and attempt < self.max_http_retries:
                    self.usage.http_retries += 1
                    self.sleep(_retry_after(resp, attempt))
                    continue
                if resp.status_code >= 400:
                    # never echo provider bodies verbatim: they can contain account details
                    raise LLMError(f"LLM provider returned HTTP {resp.status_code}")
                break
        try:
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise LLMError("LLM provider returned an unexpected response shape") from None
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


def _retry_after(resp: httpx.Response, attempt: int) -> float:
    try:
        return min(float(resp.headers.get("retry-after", "")), 30.0)
    except ValueError:
        return float(min(2 ** attempt, 30))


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
        self.usage.calls += 1
        return self.responder(system, user)
