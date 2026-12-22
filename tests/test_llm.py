"""The OpenAI-compatible client: retries, error hygiene and usage accounting (mocked HTTP, no network)."""

import json

import httpx
import pytest
from pydantic import BaseModel

from spec2code.llm import LLM, LLMError, ProviderError, Usage

SECRET = "sk-test-secret-should-never-appear"


class Answer(BaseModel):
    value: int


def client(handler) -> LLM:
    return LLM(base_url="https://llm.invalid/v1", api_key=SECRET, model="m",
               transport=httpx.MockTransport(handler), sleep=lambda s: None)


def ok(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}],
                                     "usage": {"prompt_tokens": 10, "completion_tokens": 5}})


def test_rate_limit_is_retried_and_usage_is_attributed_to_the_agent():
    responses = iter([httpx.Response(429, headers={"retry-after": "1"}), ok('{"value": 3}')])
    llm = client(lambda request: next(responses))
    assert llm.structured("s", "u", Answer, agent="judge", temperature=0.7).value == 3
    assert llm.usage.http_retries == 1 and llm.usage.calls == 1
    assert llm.usage.by_agent["judge"]["calls"] == 1 and llm.usage.by_agent["judge"]["prompt_tokens"] == 10


def test_temperature_override_is_sent():
    seen = []

    def handler(request):
        seen.append(request.read())
        return ok('{"value": 1}')

    client(handler).structured("s", "u", Answer, temperature=0.7)
    assert b'"temperature":0.7' in seen[0].replace(b" ", b"")


def test_provider_error_body_and_key_are_never_echoed():
    llm = client(lambda request: httpx.Response(401, text=f"invalid key {SECRET} for account acme@example.com"))
    with pytest.raises(LLMError) as err:
        llm.structured("s", "u", Answer)
    assert str(err.value) == "LLM provider returned HTTP 401"
    assert SECRET not in repr(llm)


def test_invalid_output_is_retried_then_fails_cleanly():
    llm = client(lambda request: ok("not json"))
    with pytest.raises(LLMError, match="still invalid after 3 attempts"):
        llm.structured("s", "u", Answer)
    assert llm.usage.calls == 3 and llm.usage.retries == 2


# ---------- provider errors: status and rate-limit headers only ----------

def test_rate_limit_headers_are_recorded_but_never_the_body():
    limited = httpx.Response(429, text=f"limit reached for org acme {SECRET}", headers={
        "retry-after": "7", "x-ratelimit-remaining-requests": "990", "x-ratelimit-remaining-tokens": "0",
        "x-ratelimit-reset-tokens": "6.5s", "set-cookie": "session=abc"})
    responses = iter([limited, ok('{"value": 2}')])
    llm = client(lambda request: next(responses))
    assert llm.structured("s", "u", Answer, agent="judge").value == 2
    [record] = llm.provider_errors
    assert record["agent"] == "judge" and record["status"] == 429 and record["final"] is False
    assert record["retry_after_s"] == 7.0 and record["window"] == "per-minute"
    assert record["headers"] == {"retry-after": "7", "x-ratelimit-remaining-requests": "990",
                                 "x-ratelimit-remaining-tokens": "0", "x-ratelimit-reset-tokens": "6.5s"}
    stored = json.dumps(record)
    assert SECRET not in stored and "acme" not in stored and "session" not in stored


def test_a_call_with_no_answer_after_every_retry_is_a_provider_failure():
    llm = client(lambda request: httpx.Response(429, headers={"retry-after": "3600"}))
    with pytest.raises(ProviderError, match="HTTP 429"):
        llm.structured("s", "u", Answer, agent="verifier")
    assert llm.usage.provider_failures == 1 and llm.usage.http_retries == 3 and llm.usage.calls == 0
    assert llm.usage.by_agent["verifier"]["provider_failures"] == 1
    assert [r["final"] for r in llm.provider_errors] == [False, False, False, True]
    assert llm.provider_errors[-1]["window"] == "longer than a minute (daily or hourly)"


def test_rpm_spaces_out_requests_including_retries():
    now = [100.0]
    slept = []

    def sleep(seconds):
        slept.append(seconds)
        now[0] += seconds

    responses = iter([httpx.Response(429, headers={"retry-after": "0"}), ok('{"value": 1}'), ok('{"value": 2}')])
    llm = LLM(base_url="https://llm.invalid/v1", api_key=SECRET, model="m", transport=httpx.MockTransport(lambda r: next(responses)),
              sleep=sleep, clock=lambda: now[0], rpm=20)
    llm.structured("s", "u", Answer)
    llm.structured("s", "u", Answer)
    # 20 per minute = one request every 3 s: the retry and the second call each wait for their slot
    assert slept == [0.0, 3.0, 3.0] and llm.usage.throttled_seconds == 6.0


def test_usage_merge_adds_counters_and_agents():
    a, b = Usage(calls=2, provider_failures=1), Usage(calls=3, throttled_seconds=1.5)
    a.by_agent = {"judge": {"calls": 2}}
    b.by_agent = {"judge": {"calls": 1}, "verifier": {"calls": 2}}
    a.merge(b)
    assert (a.calls, a.provider_failures, a.throttled_seconds) == (5, 1, 1.5)
    assert a.by_agent == {"judge": {"calls": 3}, "verifier": {"calls": 2}}


def test_max_wait_honours_a_long_retry_after_within_the_limit():
    slept = []
    responses = iter([httpx.Response(429, headers={"retry-after": "400"}), ok('{"value": 4}')])
    llm = LLM(base_url="https://llm.invalid/v1", api_key=SECRET, model="m",
              transport=httpx.MockTransport(lambda r: next(responses)), sleep=slept.append, max_wait=1200)
    assert llm.structured("s", "u", Answer).value == 4
    assert slept == [400.0] and llm.provider_errors[0]["final"] is False


def test_max_wait_stops_at_once_when_the_provider_asks_for_longer():
    seen, slept = [], []

    def handler(request):
        seen.append(1)
        return httpx.Response(429, headers={"retry-after": "5000"})

    llm = LLM(base_url="https://llm.invalid/v1", api_key=SECRET, model="m",
              transport=httpx.MockTransport(handler), sleep=slept.append, max_wait=1200)
    with pytest.raises(ProviderError, match="HTTP 429"):
        llm.structured("s", "u", Answer)
    assert len(seen) == 1 and slept == [] and llm.usage.http_retries == 0 and llm.usage.provider_failures == 1
    assert llm.provider_errors[0]["final"] is True and llm.provider_errors[0]["retry_after_s"] == 5000.0
