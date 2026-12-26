from __future__ import annotations

from typing import Any, Self

import httpx
import pytest

from app.agent.llm import (
    FallbackLLMProvider,
    GeminiProvider,
    GroqProvider,
    LLMProvider,
    LLMResponse,
    LLMServiceBusyError,
    LLMToolCall,
    _parse_retry_delay_seconds,
    _post_with_retry,
    get_llm_provider,
    set_llm_provider_override,
)
from app.config import Settings
from tests.test_genie_agent import _parse_sse
from tests.test_mcp_server import live_server_url  # noqa: F401


class _FakeAsyncClient:
    """Mock httpx.AsyncClient returning a scripted sequence of responses."""

    def __init__(self, responses: list[httpx.Response], counter: list[int]) -> None:
        self._responses = responses
        self._counter = counter

    async def __aenter__(self) -> Self:
        return self

    async def __aexit__(self, *args: object) -> None:
        return None

    async def post(self, url: str, **kwargs: Any) -> httpx.Response:
        idx = self._counter[0]
        self._counter[0] += 1
        return self._responses[idx]


def test_parse_retry_delay_from_header_and_gemini_body() -> None:
    r_header = httpx.Response(429, headers={"Retry-After": "3.5"}, text="rate limited")
    assert _parse_retry_delay_seconds(r_header) == 3.5

    r_detail = httpx.Response(
        429,
        json={
            "error": {
                "code": 429,
                "message": "Resource exhausted",
                "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "4s"}],
            }
        },
    )
    assert _parse_retry_delay_seconds(r_detail) == 4.0

    r_msg = httpx.Response(
        429,
        json={"error": {"code": 429, "message": "Quota exceeded. Please retry in 2.5s."}},
    )
    assert _parse_retry_delay_seconds(r_msg) == 2.5


@pytest.mark.asyncio
async def test_post_with_retry_retries_at_most_twice_and_respects_server_delay(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    responses = [
        httpx.Response(429, headers={"Retry-After": "2"}, json={"error": {"message": "429 #1"}}),
        httpx.Response(
            429,
            json={"error": {"details": [{"retryDelay": "3s"}], "message": "429 #2"}},
        ),
        httpx.Response(429, headers={"Retry-After": "1"}, json={"error": {"message": "429 #3"}}),
        httpx.Response(200, json={"ok": True}),  # Must NEVER be reached (max 2 retries = 3 calls)
    ]
    counter = [0]

    monkeypatch.setattr("app.agent.llm.asyncio.sleep", fake_sleep)
    monkeypatch.setattr(
        "app.agent.llm.httpx.AsyncClient",
        lambda **kwargs: _FakeAsyncClient(responses, counter),
    )

    with pytest.raises(LLMServiceBusyError):
        await _post_with_retry(
            "https://example.invalid/generateContent",
            json_body={},
            max_retries=2,
            total_timeout_sec=20.0,
        )

    assert counter[0] == 3  # 1 initial + 2 retries max
    assert sleeps == [2.0, 3.0]


@pytest.mark.asyncio
async def test_post_with_retry_aborts_immediately_when_server_delay_exceeds_time_limit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sleeps: list[float] = []

    async def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    responses = [
        httpx.Response(
            429,
            json={"error": {"details": [{"retryDelay": "45s"}], "message": "Quota exceeded"}},
        ),
    ]
    counter = [0]

    monkeypatch.setattr("app.agent.llm.asyncio.sleep", fake_sleep)
    monkeypatch.setattr(
        "app.agent.llm.httpx.AsyncClient",
        lambda **kwargs: _FakeAsyncClient(responses, counter),
    )

    with pytest.raises(LLMServiceBusyError):
        await _post_with_retry(
            "https://example.invalid/generateContent",
            json_body={},
            max_retries=2,
            total_timeout_sec=10.0,
        )

    # Server asked to wait 45s which exceeds the 10s total limit -> no hang, no sleep!
    assert counter[0] == 1
    assert sleeps == []


@pytest.mark.asyncio
async def test_gemini_falls_back_to_groq_when_groq_key_set_and_raises_when_unset() -> None:
    class BusyProvider(LLMProvider):
        async def complete(self, **kwargs: Any) -> LLMResponse:
            raise LLMServiceBusyError("429 from Gemini")

    class WorkingGroq(LLMProvider):
        async def complete(self, **kwargs: Any) -> LLMResponse:
            return LLMResponse(text="Hello from Groq fallback!", model="llama-3.3-70b-versatile")

    # 1. With fallback configured -> succeeds via fallback
    fb = FallbackLLMProvider(primary=BusyProvider(), fallback=WorkingGroq())
    resp = await fb.complete(system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tools=[])
    assert resp.text == "Hello from Groq fallback!"
    assert resp.model == "llama-3.3-70b-versatile"

    # 2. Without fallback -> propagates LLMServiceBusyError
    no_fb = FallbackLLMProvider(primary=BusyProvider(), fallback=None)
    with pytest.raises(LLMServiceBusyError):
        await no_fb.complete(system_prompt="sys", messages=[], tools=[])

    # 3. Verify get_llm_provider wires Gemini -> Groq when GROQ_API_KEY is set
    set_llm_provider_override(None)
    cfg_both = Settings(
        llm_provider="gemini",
        gemini_api_key="test-gemini-key",
        groq_api_key="test-groq-key",
    )
    wired = get_llm_provider(cfg_both)
    assert isinstance(wired, FallbackLLMProvider)
    assert isinstance(wired.primary, GeminiProvider)
    assert isinstance(wired.fallback, GroqProvider)

    cfg_gemini_only = Settings(
        llm_provider="gemini",
        gemini_api_key="test-gemini-key",
        groq_api_key="",
    )
    wired_only = get_llm_provider(cfg_gemini_only)
    assert isinstance(wired_only, GeminiProvider)


@pytest.mark.asyncio
async def test_genie_busy_error_message_and_retry_never_places_or_repeats_order(
    live_server_url: str,  # noqa: F811
) -> None:
    """Verifies requirements 3 & 4 end-to-end over SSE and DB state:
    - Busy LLM returns exact message 'The AI service is busy. Please try again shortly' + retryable=True.
    - Clicking Retry (is_retry=True) on a confirmation turn NEVER places an order (RETRY_ORDER_BLOCKED).
    - If place_order succeeds and the post-order summary LLM call hits 429, Genie still returns a
      clean confirmation (not a Retry prompt) and DB contains exactly 1 order.
    """

    class BusyOnceThenScriptedProvider(LLMProvider):
        def __init__(self, steps: list[LLMResponse | Exception]) -> None:
            self._steps = list(steps)

        async def complete(self, **kwargs: Any) -> LLMResponse:
            assert self._steps, "Ran out of scripted steps"
            nxt = self._steps.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

    provider = BusyOnceThenScriptedProvider(
        [
            # Turn 1: add D0001 + preview_order -> pending confirmation step 1
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="r1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="r2", name="preview_order", arguments={})],
                model="mock",
            ),
            LLMResponse(text="Preview: 1x Mysore Masala Dosa (₹343). Reply 'yes'.", model="mock"),
            # Turn 2: user says "yes", LLM raises 429 busy BEFORE calling place_order
            LLMServiceBusyError("Gemini 429 and no fallback"),
            # Turn 2 RETRY (is_retry=True): LLM tries to call place_order -> MUST BE BLOCKED!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="r3", name="place_order", arguments={"confirmation_id": "bound"}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="I didn't place the order on retry. Reply 'yes' again to confirm your cart.",
                model="mock",
            ),
            # Turn 3: fresh user "yes" (is_retry=False) -> place_order SUCCEEDS, then summary LLM hits 429!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="r4", name="place_order", arguments={"confirmation_id": "bound"}
                    )
                ],
                model="mock",
            ),
            LLMServiceBusyError("429 on post-order summary"),
        ]
    )
    set_llm_provider_override(provider)
    try:
        async with httpx.AsyncClient(timeout=30.0) as http:
            tok = (
                await http.post(
                    f"{live_server_url}/api/eval/token",
                    json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
                )
            ).json()["token"]
            headers = {"Authorization": f"Bearer {tok}"}

            sess_id = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            # Turn 1: preview order
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "order masala dosa"},
                headers=headers,
            )
            assert r1.status_code == 200

            # Turn 2: "yes" hits LLMServiceBusyError -> exact user-facing busy message + retryable
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r2.status_code == 200
            ev2 = _parse_sse(r2.text)
            err_events = [d for e, d in ev2 if e == "error"]
            assert len(err_events) == 1
            assert err_events[0]["message"] == "The AI service is busy. Please try again shortly"
            assert err_events[0]["retryable"] is True
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 2 RETRY: is_retry=True -> place_order MUST be hard-blocked, 0 orders placed!
            r2_retry = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes", "is_retry": True},
                headers=headers,
            )
            assert r2_retry.status_code == 200
            ev2_retry = _parse_sse(r2_retry.text)
            tr_retry = [d for e, d in ev2_retry if e == "tool_result"]
            assert tr_retry[0]["name"] == "place_order"
            assert tr_retry[0]["ok"] is False
            assert tr_retry[0]["error_code"] == "RETRY_ORDER_BLOCKED"
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 3: fresh "yes" places order, then post-order summary LLM hits 429 ->
            # Genie must NOT emit an error/Retry prompt; must return clean confirmation & 1 order.
            r3 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes", "is_retry": False},
                headers=headers,
            )
            assert r3.status_code == 200
            ev3 = _parse_sse(r3.text)
            assert [d for e, d in ev3 if e == "error"] == []
            done_events = [d for e, d in ev3 if e == "done"]
            assert len(done_events) == 1
            assert "has been placed" in done_events[0]["content"]

            orders = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert len(orders) == 1
            assert orders[0]["total_rupees"] == 343
    finally:
        set_llm_provider_override(None)
