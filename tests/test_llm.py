"""The OpenAI-compatible client: retries, error hygiene and usage accounting (mocked HTTP, no network)."""

import httpx
import pytest
from pydantic import BaseModel

from spec2code.llm import LLM, LLMError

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
