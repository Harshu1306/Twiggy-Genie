import json
from typing import Any

import httpx
import pytest

from app.agent.confirmation import (
    extract_chat_restrictions,
    is_budget_override_confirmation,
    is_explicit_confirmation,
)
from app.agent.llm import LLMProvider, LLMResponse, LLMToolCall, set_llm_provider_override
from tests.test_mcp_server import live_server_url  # noqa: F401


class ScriptedLLMProvider(LLMProvider):
    """Deterministic scripted LLM provider for testing Genie's real MCP tool-calling loop."""

    def __init__(self, responses: list[LLMResponse]) -> None:
        self._responses = list(responses)
        self.calls: list[dict[str, Any]] = []

    async def complete(
        self,
        *,
        system_prompt: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> LLMResponse:
        self.calls.append(
            {
                "system_prompt": system_prompt,
                "messages": list(messages),
                "tool_names": [t["name"] for t in tools],
            }
        )
        assert self._responses, "ScriptedLLMProvider ran out of scripted responses"
        return self._responses.pop(0)


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    cur_event = ""
    for line in raw_text.splitlines():
        if line.startswith("event: "):
            cur_event = line[len("event: ") :].strip()
        elif line.startswith("data: "):
            events.append((cur_event, json.loads(line[len("data: ") :])))
    return events


def test_confirmation_and_restriction_parsers() -> None:
    assert is_explicit_confirmation("yes") is True
    assert is_explicit_confirmation("Yes, place the order!") is True
    assert is_explicit_confirmation("haan go ahead") is True
    assert is_explicit_confirmation("confirm") is True

    # Negations, edits, and questions must NEVER count as confirmation
    assert is_explicit_confirmation("yes, but make it two") is False
    assert is_explicit_confirmation("no, cancel it") is False
    assert is_explicit_confirmation("yes?") is False
    assert is_explicit_confirmation("swap paneer for something less spicy") is False
    assert is_explicit_confirmation("order something spicy under 300") is False

    assert is_budget_override_confirmation("yes override it") is True
    assert is_budget_override_confirmation("that's fine, go over") is True
    assert is_budget_override_confirmation("no, keep under budget") is False

    ext = extract_chat_restrictions(
        "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"
    )
    assert ext.diet_override == "veg"
    assert ext.extra_allergens == ["peanut"]
    assert ext.max_budget == 300  # must NOT confuse '30 minutes' with ₹30

    ext_jain = extract_chat_restrictions("jain food, gluten free, under ₹450")
    assert ext_jain.diet_override == "jain"
    assert ext_jain.extra_allergens == ["gluten"]
    assert ext_jain.max_budget == 450


@pytest.mark.asyncio
async def test_genie_blocks_place_order_until_user_confirms_and_remembers_usual(
    live_server_url: str,  # noqa: F811
) -> None:
    # Adversarial LLM script:
    # Turn 1: tries add_to_cart + preview_order AND tries sneaking place_order in the same turn!
    # Turn 2: user says "make it two" (NOT confirmation) -> LLM tries place_order -> MUST BE BLOCKED!
    # Turn 3: user says "yes" -> LLM calls place_order -> SUCCEEDS!
    # Turn 4: new chat session ("my usual") -> system prompt contains past order memory!
    scripted = ScriptedLLMProvider(
        [
            # Turn 1: user says "order masala dosa, no peanuts"
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="c1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="c2", name="preview_order", arguments={})],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="c3", name="place_order", arguments={"confirmation_id": "ignored"}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="Here is your preview: 1x Mysore Masala Dosa (₹343). Reply 'yes' to confirm.",
                model="mock",
            ),
            # Turn 2: user says "make it two" (not a confirmation!)
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="c4", name="place_order", arguments={"confirmation_id": "ignored"}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="c5",
                        name="add_to_cart",
                        arguments={"dish_id": "D0001", "quantity": 2, "mode": "set"},
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="c6", name="preview_order", arguments={})],
                model="mock",
            ),
            LLMResponse(
                text="Updated to 2x Mysore Masala Dosa (₹686). Reply 'yes' to place the order.",
                model="mock",
            ),
            # Turn 3: user says "yes"
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="c7", name="place_order", arguments={"confirmation_id": "will-be-bound"}
                    )
                ],
                model="mock",
            ),
            LLMResponse(text="Your order is placed!", model="mock"),
            # Turn 4: new session "my usual"
            LLMResponse(text="Your usual is Mysore Masala Dosa from Chaat Hub 1!", model="mock"),
        ]
    )
    set_llm_provider_override(scripted)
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

            # Turn 1: preview runs, same-turn place_order is BLOCKED in code, peanut extracted onto cart
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "order masala dosa, no peanuts"},
                headers=headers,
            )
            assert r1.status_code == 200
            ev1 = _parse_sse(r1.text)
            tool_results_1 = [d for e, d in ev1 if e == "tool_result"]
            assert tool_results_1[0]["name"] == "add_to_cart"
            assert "peanut" in tool_results_1[0]["result"]["cart"]["effective_allergens"]
            assert tool_results_1[1]["name"] == "preview_order"
            assert tool_results_1[1]["ok"] is True
            assert tool_results_1[2]["name"] == "place_order"
            assert tool_results_1[2]["ok"] is False
            assert tool_results_1[2]["error_code"] == "USER_CONFIRMATION_REQUIRED"

            # Verify zero orders created in DB!
            orders_after_1 = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert orders_after_1 == []

            # Turn 2: "make it two" is NOT confirmation -> place_order blocked, cart updated & re-previewed
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "make it two"},
                headers=headers,
            )
            ev2 = _parse_sse(r2.text)
            tool_results_2 = [d for e, d in ev2 if e == "tool_result"]
            assert tool_results_2[0]["name"] == "place_order"
            assert tool_results_2[0]["ok"] is False
            assert tool_results_2[0]["error_code"] == "USER_CONFIRMATION_REQUIRED"
            assert tool_results_2[1]["name"] == "add_to_cart"
            assert tool_results_2[1]["result"]["cart"]["total_rupees"] == 686

            # Turn 3: "yes" -> place_order executes over real /mcp and creates the order!
            r3 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            ev3 = _parse_sse(r3.text)
            order_events = [d for e, d in ev3 if e == "order_update"]
            assert len(order_events) == 1
            assert order_events[0]["order"]["total_rupees"] == 686

            orders_after_3 = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert len(orders_after_3) == 1
            assert orders_after_3[0]["total_rupees"] == 686

            # Turn 4: new chat session sees past order in system prompt ('my usual' preference memory)
            sess2_id = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]
            r4 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess2_id}/messages",
                json={"content": "order my usual"},
                headers=headers,
            )
            assert r4.status_code == 200
            last_sys_prompt = scripted.calls[-1]["system_prompt"]
            assert "Mysore Masala Dosa" in last_sys_prompt
            assert "D0001" in last_sys_prompt
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_genie_high_value_requires_budget_override_and_two_separate_yes_turns(
    live_server_url: str,  # noqa: F811
) -> None:
    scripted = ScriptedLLMProvider(
        [
            # Turn 1: user asks for 10 dosas (₹3,430, profile budget ₹400)
            # LLM tries override_profile_budget=True prematurely -> stripped by code gate!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="h1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 10}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="h2",
                        name="preview_order",
                        arguments={"override_profile_budget": True},
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="This costs ₹3,430, exceeding your ₹400 default budget. Override budget?",
                model="mock",
            ),
            # Turn 2: user agrees to override budget -> preview_order succeeds -> step 1 pending
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="h3",
                        name="preview_order",
                        arguments={"override_profile_budget": True},
                    )
                ],
                model="mock",
            ),
            LLMResponse(text="Preview ready (₹3,430). Reply 'yes' to confirm.", model="mock"),
            # Turn 3: user sends FIRST "yes" -> step 1 returns second_confirmation_id;
            # LLM greedily tries calling place_order AGAIN in the same turn -> BLOCKED in code!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(id="h4", name="place_order", arguments={"confirmation_id": "s1"})
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(id="h5", name="place_order", arguments={"confirmation_id": "s2"})
                ],
                model="mock",
            ),
            LLMResponse(
                text="Order is above ₹2,000. Please reply 'yes' a second time to place it.",
                model="mock",
            ),
            # Turn 4: user sends SECOND "yes" -> step 2 places the order!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(id="h6", name="place_order", arguments={"confirmation_id": "s2"})
                ],
                model="mock",
            ),
            LLMResponse(text="High-value order placed!", model="mock"),
        ]
    )
    set_llm_provider_override(scripted)
    try:
        async with httpx.AsyncClient(timeout=30.0) as http:
            tok = (
                await http.post(
                    f"{live_server_url}/api/eval/token",
                    json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 400},
                )
            ).json()["token"]
            headers = {"Authorization": f"Bearer {tok}"}
            sess_id = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            # Turn 1: hits BUDGET_EXCEEDED even though LLM tried setting override_profile_budget=True
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "order 10 masala dosas for the office"},
                headers=headers,
            )
            tr1 = [d for e, d in _parse_sse(r1.text) if e == "tool_result"]
            assert tr1[1]["name"] == "preview_order"
            assert tr1[1]["ok"] is False
            assert tr1[1]["error_code"] == "BUDGET_EXCEEDED"

            # Turn 2: user agrees to override budget
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes, override my budget"},
                headers=headers,
            )
            tr2 = [d for e, d in _parse_sse(r2.text) if e == "tool_result"]
            assert tr2[0]["name"] == "preview_order"
            assert tr2[0]["ok"] is True
            assert tr2[0]["result"]["requires_high_value_ack"] is True

            # Turn 3: FIRST "yes" triggers step-1 -> step-2 token, blocks immediate second call
            r3 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            tr3 = [d for e, d in _parse_sse(r3.text) if e == "tool_result"]
            assert tr3[0]["error_code"] == "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED"
            assert tr3[1]["error_code"] == "SECOND_USER_CONFIRMATION_REQUIRED"
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 4: SECOND "yes" places the ₹3,430 order!
            r4 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            tr4 = [d for e, d in _parse_sse(r4.text) if e == "tool_result"]
            assert tr4[0]["ok"] is True
            assert tr4[0]["result"]["order"]["total_rupees"] == 3430
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_edit_message_rewinds_history_invalidates_confirmation_and_keeps_cart_and_placed_orders(
    live_server_url: str,  # noqa: F811
) -> None:
    scripted = ScriptedLLMProvider(
        [
            # Turn 1: add D0001 and preview_order -> pending confirmation step 1
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="e1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="e2", name="preview_order", arguments={})],
                model="mock",
            ),
            LLMResponse(text="Preview ready for 1x Mysore Masala Dosa (₹343). Reply 'yes'.", model="mock"),
            # Turn 2: user says "wait, tell me the spice level" (non-confirmation)
            LLMResponse(text="Its spice level is 4/5.", model="mock"),
            # Edit Turn 2 -> "yes": LLM attempts place_order with old confirmation -> MUST BE BLOCKED!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="e3", name="place_order", arguments={"confirmation_id": "stale_conf"}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="Your earlier confirmation was invalidated after editing. Let me re-preview.",
                model="mock",
            ),
            # Turn 3: fresh preview_order so we can legitimately place an order
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="e4", name="preview_order", arguments={})],
                model="mock",
            ),
            LLMResponse(text="Fresh preview ready. Reply 'yes' to confirm.", model="mock"),
            # Turn 4: user says "yes" -> places the real order
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="e5", name="place_order", arguments={"confirmation_id": "bound"}
                    )
                ],
                model="mock",
            ),
            LLMResponse(text="Order placed!", model="mock"),
            # Edit Turn 1 AFTER order was already placed -> keeps order & emits edit_notice
            LLMResponse(text="Sure, looking for a fresh lunch option!", model="mock"),
        ]
    )
    set_llm_provider_override(scripted)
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

            # Turn 1: preview creates confirmation_id and puts D0001 in cart
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "order masala dosa"},
                headers=headers,
            )
            ev1 = _parse_sse(r1.text)
            msg1_id = next(d["id"] for e, d in ev1 if e == "user_message")
            old_conf_id = next(
                d["result"]["confirmation_id"]
                for e, d in ev1
                if e == "tool_result" and d["name"] == "preview_order"
            )

            # Turn 2: follow-up question
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "how spicy is it?"},
                headers=headers,
            )
            ev2 = _parse_sse(r2.text)
            msg2_id = next(d["id"] for e, d in ev2 if e == "user_message")
            assistant2_id = next(d["message_id"] for e, d in ev2 if e == "done")

            # Editing an assistant message must be rejected with 400
            bad_edit = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages/{assistant2_id}/edit",
                json={"content": "cannot edit assistant"},
                headers=headers,
            )
            assert bad_edit.status_code == 400
            assert bad_edit.json()["error_code"] == "INVALID_EDIT_TARGET"

            # Edit Turn 2 into "yes": MUST invalidate pending confirmation & block place_order!
            r_edit_yes = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages/{msg2_id}/edit",
                json={"content": "yes"},
                headers=headers,
            )
            assert r_edit_yes.status_code == 200
            ev_edit = _parse_sse(r_edit_yes.text)
            tr_edit = [d for e, d in ev_edit if e == "tool_result"]
            assert tr_edit[0]["name"] == "place_order"
            assert tr_edit[0]["ok"] is False
            assert tr_edit[0]["error_code"] == "NO_PENDING_CONFIRMATION"

            # Zero orders placed, old confirmation expired even via REST, cart stays untouched!
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []
            rest_old = await http.post(
                f"{live_server_url}/api/orders",
                json={"confirmation_id": old_conf_id},
                headers=headers,
            )
            assert rest_old.status_code == 410
            assert rest_old.json()["error_code"] == "CONFIRMATION_EXPIRED"

            cart_now = (await http.get(f"{live_server_url}/api/cart", headers=headers)).json()[
                "cart"
            ]
            assert len(cart_now["items"]) == 1
            assert cart_now["items"][0]["dish_id"] == "D0001"

            # History check: Turn 2's old text ("how spicy is it?") was removed from DB history
            sess_detail = (
                await http.get(f"{live_server_url}/api/chat/sessions/{sess_id}", headers=headers)
            ).json()
            contents = [m["content"] for m in sess_detail["messages"]]
            assert "how spicy is it?" not in contents
            assert "Its spice level is 4/5." not in contents

            # Now do a fresh preview + fresh "yes" to place a real order
            await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "preview again"},
                headers=headers,
            )
            await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            placed_orders = (
                await http.get(f"{live_server_url}/api/orders", headers=headers)
            ).json()
            assert len(placed_orders) == 1
            placed_id = placed_orders[0]["id"]

            # Edit Turn 1 AFTER the order was placed:
            # 1) removes later chat messages from agent history
            # 2) emits edit_notice telling user placed orders cannot be undone
            # 3) keeps the placed order intact in /api/orders!
            r_edit_after = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages/{msg1_id}/edit",
                json={"content": "order idli instead"},
                headers=headers,
            )
            assert r_edit_after.status_code == 200
            ev_after = _parse_sse(r_edit_after.text)
            edit_notices = [d for e, d in ev_after if e == "edit_notice"]
            assert len(edit_notices) == 1
            assert placed_id in edit_notices[0]["placed_order_ids"]
            assert "cannot be undone" in (edit_notices[0]["notice"] or "").lower()

            # Placed order is still intact in Recent Orders
            still_orders = (
                await http.get(f"{live_server_url}/api/orders", headers=headers)
            ).json()
            assert len(still_orders) == 1
            assert still_orders[0]["id"] == placed_id

            # Agent history only has the new edited Turn 1 + its reply
            sess_final = (
                await http.get(f"{live_server_url}/api/chat/sessions/{sess_id}", headers=headers)
            ).json()
            assert [m["content"] for m in sess_final["messages"]] == [
                "order idli instead",
                "Sure, looking for a fresh lunch option!",
            ]
    finally:
        set_llm_provider_override(None)
