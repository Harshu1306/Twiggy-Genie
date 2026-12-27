from __future__ import annotations

import logging
from typing import Any, Self

import httpx
import pytest

from app.agent.llm import (
    FallbackLLMProvider,
    GeminiProvider,
    GroqProvider,
    LLMProvider,
    LLMProviderError,
    LLMResponse,
    LLMServiceBusyError,
    LLMToolCall,
    _parse_retry_delay_seconds,
    _post_with_retry,
    get_llm_provider,
    retry_status_notifier,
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
            provider_name="gemini",
            model="gemini-2.5-flash",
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
            provider_name="gemini",
            model="gemini-2.5-flash",
            max_retries=2,
            total_timeout_sec=10.0,
        )

    assert counter[0] == 1
    assert sleeps == []


def test_default_provider_wires_three_tier_groq_groq_gemini_fallback_chain() -> None:
    set_llm_provider_override(None)
    cfg_default = Settings(
        groq_api_key="gsk_test_secret_123",
        gemini_api_key="AIza_test_secret_456",
        groq_model="openai/gpt-oss-120b",
        groq_fallback_model="openai/gpt-oss-20b",
        gemini_model="gemini-2.5-flash",
        llm_max_output_tokens=512,
    )
    wired = get_llm_provider(cfg_default)
    assert isinstance(wired, FallbackLLMProvider)
    assert len(wired.providers) == 3
    assert isinstance(wired.providers[0], GroqProvider)
    assert wired.providers[0].model == "openai/gpt-oss-120b"
    assert wired.providers[0].max_output_tokens == 512
    assert isinstance(wired.providers[1], GroqProvider)
    assert wired.providers[1].model == "openai/gpt-oss-20b"
    assert isinstance(wired.providers[2], GeminiProvider)
    assert wired.providers[2].model == "gemini-2.5-flash"

    # Custom models via env vars are honored (and deduplicated when primary == fallback)
    cfg_custom = Settings(
        llm_provider="groq",
        groq_api_key="gsk_test_secret_123",
        groq_model="openai/gpt-oss-20b",
        groq_fallback_model="qwen/qwen3.8-27b",
        gemini_api_key="AIza_test_secret_456",
        gemini_model="gemini-2.0-flash",
    )
    wired_custom = get_llm_provider(cfg_custom)
    assert isinstance(wired_custom, FallbackLLMProvider)
    assert [getattr(p, "model", None) for p in wired_custom.providers] == [
        "openai/gpt-oss-20b",
        "qwen/qwen3.8-27b",
        "gemini-2.0-flash",
    ]

    # Single Groq provider when GEMINI_API_KEY and GROQ_FALLBACK_MODEL are unset
    cfg_groq_only = Settings(
        llm_provider="groq",
        groq_api_key="gsk_test_secret_123",
        groq_fallback_model="",
        gemini_api_key="",
    )
    wired_only = get_llm_provider(cfg_groq_only)
    assert isinstance(wired_only, GroqProvider)


@pytest.mark.asyncio
async def test_groq_short_429_retries_once_with_waiting_status_and_three_tier_fallback(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="twiggy.llm")
    sleeps: list[float] = []
    statuses: list[str] = []

    async def fake_sleep(sec: float) -> None:
        sleeps.append(sec)

    monkeypatch.setattr("app.agent.llm.asyncio.sleep", fake_sleep)

    # 1. Groq returns 429 with short Retry-After (2s) -> notifies waiting status, sleeps once,
    #    and succeeds on the single retry!
    captured_bodies: list[dict[str, Any]] = []

    class _CapturingClient(_FakeAsyncClient):
        async def post(self, url: str, **kwargs: Any) -> httpx.Response:
            captured_bodies.append(kwargs.get("json") or {})
            return await super().post(url, **kwargs)

    short_429_then_ok = [
        httpx.Response(
            429,
            headers={"Retry-After": "2"},
            json={"error": {"code": "rate_limit_exceeded", "message": "Please try again in 2s"}},
        ),
        httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"role": "assistant", "content": "Recovered after wait!"},
                    }
                ],
                "usage": {
                    "prompt_tokens": 111,
                    "completion_tokens": 22,
                    "completion_tokens_details": {"reasoning_tokens": 12},
                },
            },
        ),
    ]
    c_wait = [0]
    monkeypatch.setattr(
        "app.agent.llm.httpx.AsyncClient",
        lambda **kwargs: _CapturingClient(short_429_then_ok, c_wait),
    )
    tok_ctx = retry_status_notifier.set(statuses.append)
    try:
        g1 = GroqProvider(api_key="gsk_secret_1", model="openai/gpt-oss-120b", max_output_tokens=480)
        r_wait = await g1.complete(
            system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tools=[]
        )
    finally:
        retry_status_notifier.reset(tok_ctx)

    assert r_wait.text == "Recovered after wait!"
    assert r_wait.finish_reason == "stop"
    assert r_wait.reasoning_tokens == 12
    assert c_wait[0] == 2
    assert sleeps == [2.0]
    assert statuses == ["Genie is waiting a moment..."]
    assert captured_bodies[0].get("max_tokens") == 480
    assert captured_bodies[0].get("reasoning_effort") == "low"

    # 2. 3-tier fallback: Groq primary 429 (long retry-after=30s -> no wait!) ->
    #    Groq secondary 429 (long retry-after=25s -> no wait!) -> Gemini 200!
    sleeps.clear()
    statuses.clear()
    three_tier_resps = [
        httpx.Response(429, headers={"Retry-After": "30"}, json={"error": {"code": "rate_limit_exceeded"}}),
        httpx.Response(429, headers={"Retry-After": "25"}, json={"error": {"code": "rate_limit_exceeded"}}),
        httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Third-tier Gemini reply"}]}}],
                "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 15},
            },
        ),
    ]
    c_chain = [0]
    monkeypatch.setattr(
        "app.agent.llm.httpx.AsyncClient",
        lambda **kwargs: _FakeAsyncClient(three_tier_resps, c_chain),
    )
    chain = FallbackLLMProvider(
        providers=[
            GroqProvider(api_key="gsk_secret_1", model="openai/gpt-oss-120b"),
            GroqProvider(api_key="gsk_secret_1", model="openai/gpt-oss-20b"),
            GeminiProvider(api_key="AIza_secret_2", model="gemini-2.5-flash"),
        ]
    )
    r_chain = await chain.complete(
        system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tools=[]
    )
    assert r_chain.text == "Third-tier Gemini reply"
    assert r_chain.model == "gemini-2.5-flash"
    assert c_chain[0] == 3
    assert sleeps == []  # Long retry-after skipped immediately!

    logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "LLM usage provider=groq model=openai/gpt-oss-120b finish_reason=stop" in logs
    assert "content_len=21 tool_calls=0 input_tokens=111 output_tokens=22 reasoning_tokens=12 total_tokens=133" in logs
    assert "LLM usage provider=gemini model=gemini-2.5-flash" in logs
    assert "input_tokens=90 output_tokens=15 reasoning_tokens=0 total_tokens=105" in logs
    assert "gsk_secret_1" not in logs
    assert "AIza_secret_2" not in logs


@pytest.mark.asyncio
async def test_groq_success_fallback_to_gemini_and_both_failing_with_safe_logging(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO, logger="twiggy.llm")
    secret_groq = "gsk_SUPER_SECRET_GROQ_KEY_999"
    secret_gemini = "AIza_SUPER_SECRET_GEMINI_KEY_888"

    async def fast_sleep(_sec: float) -> None:
        return None

    monkeypatch.setattr("app.agent.llm.asyncio.sleep", fast_sleep)

    # 1. Groq primary succeeds (HTTP 200) -> Gemini is NOT called
    groq_ok_responses = [
        httpx.Response(
            200,
            json={
                "choices": [{"message": {"role": "assistant", "content": "Hello from Groq!"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5},
            },
        )
    ]
    c1 = [0]
    monkeypatch.setattr(
        "app.agent.llm.httpx.AsyncClient",
        lambda **kwargs: _FakeAsyncClient(groq_ok_responses, c1),
    )
    fb = FallbackLLMProvider(
        primary=GroqProvider(api_key=secret_groq, model="openai/gpt-oss-120b"),
        fallback=GeminiProvider(api_key=secret_gemini, model="gemini-2.5-flash"),
    )
    resp_ok = await fb.complete(
        system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tools=[]
    )
    assert resp_ok.text == "Hello from Groq!"
    assert resp_ok.model == "openai/gpt-oss-120b"
    assert c1[0] == 1

    # 2. Groq returns 404 model_not_found -> immediately falls back to Gemini (HTTP 200)
    groq_404_then_gemini_200 = [
        httpx.Response(
            404,
            json={"error": {"code": "model_not_found", "message": "model does not exist"}},
        ),
        httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Recovered via Gemini fallback!"}]}}],
                "usageMetadata": {"promptTokenCount": 12, "candidatesTokenCount": 6},
            },
        ),
    ]
    c2 = [0]
    monkeypatch.setattr(
        "app.agent.llm.httpx.AsyncClient",
        lambda **kwargs: _FakeAsyncClient(groq_404_then_gemini_200, c2),
    )
    resp_fb = await fb.complete(
        system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tools=[]
    )
    assert resp_fb.text == "Recovered via Gemini fallback!"
    assert resp_fb.model == "gemini-2.5-flash"
    assert c2[0] == 2  # 1 failed Groq 404 (no pointless retries) + 1 successful Gemini call

    # 3. Both Groq (404) and Gemini (429 x3) fail -> raises LLMServiceBusyError without raw URL
    both_fail = [
        httpx.Response(404, json={"error": {"code": "model_not_found"}}),
        httpx.Response(429, headers={"Retry-After": "0"}, json={"error": {"code": 429}}),
        httpx.Response(429, headers={"Retry-After": "0"}, json={"error": {"code": 429}}),
        httpx.Response(429, headers={"Retry-After": "0"}, json={"error": {"code": 429}}),
    ]
    c3 = [0]
    monkeypatch.setattr(
        "app.agent.llm.httpx.AsyncClient",
        lambda **kwargs: _FakeAsyncClient(both_fail, c3),
    )
    with pytest.raises(LLMServiceBusyError) as exc_info:
        await fb.complete(
            system_prompt="sys", messages=[{"role": "user", "content": "hi"}], tools=[]
        )
    assert "https://" not in str(exc_info.value)

    # Verify logs contain provider, model, and status, and NEVER contain any API key!
    all_logs = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "provider=groq" in all_logs
    assert "model=openai/gpt-oss-120b" in all_logs
    assert "status=200" in all_logs
    assert "status=404" in all_logs
    assert "provider=gemini" in all_logs
    assert "model=gemini-2.5-flash" in all_logs
    assert "status=429" in all_logs
    assert secret_groq not in all_logs
    assert secret_gemini not in all_logs


@pytest.mark.asyncio
async def test_genie_never_repeats_executed_tool_calls_masks_raw_urls_and_never_duplicates_orders(
    live_server_url: str,  # noqa: F811
) -> None:
    """Verifies end-to-end over SSE & DB:
    1. Duplicate add_to_cart within the same turn AND across a Retry is NOT re-executed (qty stays 1).
    2. Provider 404/429 errors return a friendly retryable message with NO raw URLs.
    3. Clicking Retry on a confirmation turn NEVER places an order (RETRY_ORDER_BLOCKED).
    4. Post-order LLM failure returns clean confirmation (not Retry) and DB has exactly 1 order.
    """

    class ScriptedStepsProvider(LLMProvider):
        force_llm_loop = True

        def __init__(self, steps: list[LLMResponse | Exception]) -> None:
            self._steps = list(steps)

        async def complete(self, **kwargs: Any) -> LLMResponse:
            assert self._steps, "Ran out of scripted steps"
            nxt = self._steps.pop(0)
            if isinstance(nxt, Exception):
                raise nxt
            return nxt

    provider = ScriptedStepsProvider(
        [
            # Turn 1: LLM calls add_to_cart(D0001, qty=1), then tries the EXACT same add_to_cart
            # again in the next step -> deduplicated (qty stays 1!), then LLM fails with 404!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="d1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}
                    )
                ],
                model="openai/gpt-oss-120b",
            ),
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="d2", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}
                    )
                ],
                model="openai/gpt-oss-120b",
            ),
            LLMProviderError(
                "https://api.groq.com/openai/v1/chat/completions returned 404",
                provider="groq",
                model="bad-model",
                status_code=404,
            ),
            # Turn 1 RETRY (is_retry=True): LLM tries add_to_cart(D0001, qty=1) AGAIN -> skipped!
            # Then calls preview_order -> succeeds with qty=1 (NOT 2 or 3!).
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="d3", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}
                    )
                ],
                model="openai/gpt-oss-120b",
            ),
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="d4", name="preview_order", arguments={})],
                model="openai/gpt-oss-120b",
            ),
            LLMResponse(
                text="Preview: 1x Mysore Masala Dosa (₹343). Reply 'yes'.",
                model="openai/gpt-oss-120b",
            ),
            # Turn 2: user says "yes", LLM raises 429 busy BEFORE calling place_order
            LLMServiceBusyError("429 busy", provider="gemini", model="gemini-2.5-flash", status_code=429),
            # Turn 2 RETRY (is_retry=True): LLM tries to call place_order -> MUST BE BLOCKED!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="d5", name="place_order", arguments={"confirmation_id": "bound"}
                    )
                ],
                model="openai/gpt-oss-120b",
            ),
            LLMResponse(
                text="I didn't place the order on retry. Reply 'yes' again to confirm your cart.",
                model="openai/gpt-oss-120b",
            ),
            # Turn 3: fresh user "yes" (is_retry=False) -> place_order SUCCEEDS, then summary LLM hits 429!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="d6", name="place_order", arguments={"confirmation_id": "bound"}
                    )
                ],
                model="openai/gpt-oss-120b",
            ),
            LLMServiceBusyError("429 on post-order summary", provider="gemini", model="gemini-2.5-flash", status_code=429),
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

            # Turn 1: add_to_cart runs once, duplicate is skipped, then 404 emits friendly msg with NO URL
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "order masala dosa"},
                headers=headers,
            )
            assert r1.status_code == 200
            ev1 = _parse_sse(r1.text)
            err1 = [d for e, d in ev1 if e == "error"]
            assert len(err1) == 1
            assert err1[0]["retryable"] is True
            assert "http" not in err1[0]["message"].lower()
            assert "groq.com" not in err1[0]["message"].lower()

            cart_after_1 = (await http.get(f"{live_server_url}/api/cart", headers=headers)).json()["cart"]
            assert cart_after_1["items"][0]["quantity"] == 1  # NOT 2!

            # Turn 1 RETRY: add_to_cart is STILL NOT repeated; preview_order finishes cleanly with qty=1
            r1_retry = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "order masala dosa", "is_retry": True},
                headers=headers,
            )
            assert r1_retry.status_code == 200
            ev1_retry = _parse_sse(r1_retry.text)
            assert [d for e, d in ev1_retry if e == "error"] == []
            cart_after_retry = (await http.get(f"{live_server_url}/api/cart", headers=headers)).json()["cart"]
            assert cart_after_retry["items"][0]["quantity"] == 1  # Still 1, never repeated!

            # Turn 2: "yes" hits LLMServiceBusyError -> exact friendly busy message + retryable
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r2.status_code == 200
            ev2 = _parse_sse(r2.text)
            err2 = [d for e, d in ev2 if e == "error"]
            assert len(err2) == 1
            assert err2[0]["message"] == "The AI service is busy. Please try again shortly"
            assert err2[0]["retryable"] is True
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


@pytest.mark.asyncio
async def test_gemini_fallback_adds_thought_signature_and_groups_parallel_tool_responses(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Regression test: Groq -> Gemini mid-turn fallback must include thoughtSignature on
    replayed functionCall parts and group consecutive tool responses into one user turn."""
    captured: list[dict[str, Any]] = []

    class _CapturingClient(_FakeAsyncClient):
        async def post(self, url: str, **kwargs: Any) -> httpx.Response:
            captured.append(kwargs.get("json") or {})
            return await super().post(url, **kwargs)

    responses = [
        httpx.Response(
            200,
            json={
                "candidates": [{"content": {"parts": [{"text": "Found two options for you."}]}}],
                "usageMetadata": {"promptTokenCount": 120, "candidatesTokenCount": 12},
            },
        )
    ]
    counter = [0]
    monkeypatch.setattr(
        "app.agent.llm.httpx.AsyncClient",
        lambda **kwargs: _CapturingClient(responses, counter),
    )

    provider = GeminiProvider(api_key="AIza_test_only", model="gemini-2.5-flash")
    # Messages produced by Groq on round 1 (no raw_parts) with 2 parallel tool calls
    messages = [
        {"role": "user", "content": "show veg dinner options"},
        {
            "role": "assistant",
            "content": "",
            "tool_calls": [
                {"id": "c1", "name": "search_restaurants", "arguments": {"query": "veg"}},
                {"id": "c2", "name": "get_menu", "arguments": {"restaurant_id": "R001"}},
            ],
        },
        {"role": "tool", "tool_call_id": "c1", "name": "search_restaurants", "content": '{"restaurants": []}'},
        {"role": "tool", "tool_call_id": "c2", "name": "get_menu", "content": '{"dishes": []}'},
    ]

    resp = await provider.complete(system_prompt="sys", messages=messages, tools=[])
    assert resp.text == "Found two options for you."
    assert len(captured) == 1

    contents = captured[0]["contents"]
    assert len(contents) == 3  # user, model(2 functionCalls), user(2 grouped functionResponses)
    assert contents[1]["role"] == "model"
    assert len(contents[1]["parts"]) == 2
    for part in contents[1]["parts"]:
        assert "functionCall" in part
        assert part.get("thoughtSignature") == "skip_thought_signature_validator"

    assert contents[2]["role"] == "user"
    assert len(contents[2]["parts"]) == 2
    assert contents[2]["parts"][0]["functionResponse"]["name"] == "search_restaurants"
    assert contents[2]["parts"][1]["functionResponse"]["name"] == "get_menu"
