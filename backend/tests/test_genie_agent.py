import json
from typing import Any

import httpx
import pytest

from app.agent.confirmation import (
    extract_chat_restrictions,
    is_budget_override_confirmation,
    is_cart_replace_confirmation,
    is_explicit_confirmation,
    is_option_selection,
    parse_option_index,
)
from app.agent.genie import _compact_tool_result_for_llm
from app.agent.llm import LLMProvider, LLMResponse, LLMToolCall, set_llm_provider_override
from tests.test_mcp_server import live_server_url  # noqa: F401


class ScriptedLLMProvider(LLMProvider):
    """Deterministic scripted LLM provider for testing Genie's real MCP tool-calling loop."""

    force_llm_loop = True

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

    # Negations, edits, info-requests, and questions must NEVER count as confirmation
    assert is_explicit_confirmation("yes, but make it two") is False
    assert is_explicit_confirmation("no, cancel it") is False
    assert is_explicit_confirmation("yes?") is False
    assert is_explicit_confirmation("swap paneer for something less spicy") is False
    assert is_explicit_confirmation("order something spicy under 300") is False
    assert is_explicit_confirmation("yes, show me the menu") is False
    assert is_explicit_confirmation("confirm the price") is False
    assert is_explicit_confirmation("yes, tell me the ETA") is False
    assert is_explicit_confirmation("confirm the total") is False
    assert is_explicit_confirmation("yes, check the menu") is False
    assert is_explicit_confirmation("yes, override my budget") is False

    assert is_budget_override_confirmation("yes override it") is True
    assert is_budget_override_confirmation("yes, override my budget") is True
    assert is_budget_override_confirmation("that's fine, go over") is True
    assert is_budget_override_confirmation("no, keep under budget") is False
    assert is_budget_override_confirmation("yes, show me the menu") is False

    ext = extract_chat_restrictions(
        "order something spicy under 300 that arrives in 30 minutes, no peanuts, I am vegetarian"
    )
    assert ext.diet_override == "veg"
    assert ext.extra_allergens == ["peanut"]
    assert ext.unsupported_allergens == []
    assert ext.max_budget == 300  # must NOT confuse '30 minutes' with ₹30

    ext_jain = extract_chat_restrictions("jain food, gluten free, under ₹450")
    assert ext_jain.diet_override == "jain"
    assert ext_jain.extra_allergens == ["gluten"]
    assert ext_jain.unsupported_allergens == []
    assert ext_jain.max_budget == 450

    ext_sesame = extract_chat_restrictions("I am allergic to sesame, order lunch")
    assert "sesame" in ext_sesame.extra_allergens
    assert ext_sesame.unsupported_allergens == ["sesame"]

    ext_mustard = extract_chat_restrictions("sesame-free veg biryani without mustard")
    assert ext_mustard.unsupported_allergens == ["mustard", "sesame"]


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


def test_option_selection_and_cart_replace_parsers() -> None:
    assert is_option_selection("1") is True
    assert is_option_selection("2.") is True
    assert is_option_selection("the second one") is True
    assert is_option_selection("option 3") is True
    assert is_option_selection("pick 1") is True
    assert is_option_selection("yes") is False
    assert is_option_selection("which one?") is False

    assert is_cart_replace_confirmation("replace the cart") is True
    assert is_cart_replace_confirmation("replace with 2") is True
    assert is_cart_replace_confirmation("clear my cart and get option 1") is True
    assert is_cart_replace_confirmation("start fresh") is True
    # Bare "yes" or negations must NEVER clear/replace the cart
    assert is_cart_replace_confirmation("yes") is False
    assert is_cart_replace_confirmation("sure") is False
    assert is_cart_replace_confirmation("don't replace my cart") is False
    assert is_cart_replace_confirmation("keep my cart") is False


@pytest.mark.asyncio
async def test_spicy_under_300_with_existing_cart_suggestions_unclear_yes_and_safe_replace(
    live_server_url: str,  # noqa: F811
) -> None:
    """Reproduces and verifies the exact conversation:
    - Cart already has 1x Mysore Masala Dosa (D0001) from Chaat Hub 1 (R001) with an old preview.
    - Turn 1: "Order something spicy under ₹300 that arrives in 30 minutes"
      -> searches first, shows 2 real safe suggestions (dish, restaurant, price, ETA, spice),
         lists current cart item, blocks silent replace_cart=True, invalidates old confirmation.
    - Turn 2: "yes" (unclear) -> NEVER places an order (NO_PENDING_CONFIRMATION) and NEVER clears
      the cart (CART_REPLACE_CONFIRMATION_REQUIRED); asks user to pick a number instead.
    - Turn 3: "the second one" -> replaces cart with D0604 (Kadai Paneer, ₹272), previews order,
      blocks same-turn place_order.
    - Turn 4: "yes" -> places the previewed order (1 order total, ₹272).
    """
    scripted = ScriptedLLMProvider(
        [
            # Pre-turn: create an existing cart item + pending preview on R001
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="p1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="p2", name="preview_order", arguments={})],
                model="mock",
            ),
            LLMResponse(
                text="Preview ready: 1x Mysore Masala Dosa (₹343) from Chaat Hub 1. Reply 'yes'.",
                model="mock",
            ),
            # Turn 1: "Order something spicy under ₹300 that arrives in 30 minutes"
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="s1",
                        name="search_restaurants",
                        arguments={
                            "city": "Bengaluru",
                            "max_dish_price": 300,
                            "max_eta_minutes": 30,
                            "spice_min": 3,
                            "open_only": True,
                        },
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="s2",
                        name="get_menu",
                        arguments={
                            "restaurant_id": "R025",
                            "max_price": 300,
                            "max_eta_minutes": 30,
                            "spice_min": 3,
                            "safe_only": True,
                        },
                    )
                ],
                model="mock",
            ),
            # Adversarial attempt to clear/replace existing cart before user chooses -> BLOCKED!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="s3",
                        name="add_to_cart",
                        arguments={"dish_id": "D0601", "quantity": 1, "replace_cart": True},
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text=(
                    "Here are 2 spicy options under ₹300 arriving within 30 minutes:\n"
                    "1. Kadai Paneer — Dosa Co 25, ₹272, ~28 min ETA, spice 4/5\n"
                    "2. Kadai Paneer — Dosa Co 25, ₹272, ~26 min ETA, spice 3/5\n\n"
                    "Your cart currently has 1x Mysore Masala Dosa (₹343) from Chaat Hub 1. "
                    "Since these are from a different restaurant, you can replace the cart or "
                    "keep your current cart. Which option would you like to replace your cart with?"
                ),
                model="mock",
            ),
            # Turn 2: user replies unclear "yes" -> tries BOTH place_order and replace_cart ->
            # BOTH MUST BE BLOCKED IN CODE!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="s4", name="place_order", arguments={"confirmation_id": "stale_old"}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="s5",
                        name="add_to_cart",
                        arguments={"dish_id": "D0601", "quantity": 1, "replace_cart": True},
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text=(
                    "Please pick a number (1 or 2) so I know which dish you want to "
                    "replace your cart with."
                ),
                model="mock",
            ),
            # Turn 3: user replies "the second one" -> replaces cart with D0604 and previews!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="s6",
                        name="add_to_cart",
                        arguments={"dish_id": "D0604", "quantity": 1, "replace_cart": True},
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="s7", name="preview_order", arguments={})],
                model="mock",
            ),
            # Adversarial same-turn place_order -> BLOCKED!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(id="s8", name="place_order", arguments={"confirmation_id": "now"})
                ],
                model="mock",
            ),
            LLMResponse(
                text=(
                    "Cart preview: 1x Kadai Paneer from Dosa Co 25 — ₹272, ~26 min ETA. "
                    "Reply 'yes' to confirm."
                ),
                model="mock",
            ),
            # Turn 4: user replies "yes" after seeing preview -> places order!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="s9", name="place_order", arguments={"confirmation_id": "bound"}
                    )
                ],
                model="mock",
            ),
            LLMResponse(text="Order placed for 1x Kadai Paneer (₹272)!", model="mock"),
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

            # Pre-turn: add D0001 and create a pending preview confirmation
            r_pre = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "order masala dosa"},
                headers=headers,
            )
            ev_pre = _parse_sse(r_pre.text)
            old_conf_id = next(
                d["result"]["confirmation_id"]
                for e, d in ev_pre
                if e == "tool_result" and d["name"] == "preview_order"
            )

            # Turn 1: spicy under ₹300 within 30 minutes
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "Order something spicy under ₹300 that arrives in 30 minutes"},
                headers=headers,
            )
            assert r1.status_code == 200
            ev1 = _parse_sse(r1.text)
            tr1 = [d for e, d in ev1 if e == "tool_result"]
            done1 = next(d for e, d in ev1 if e == "done")

            # Verify system prompt surfaced existing cart notice and suggestion rules
            sys_prompt_t1 = scripted.calls[3]["system_prompt"]
            assert "EXISTING CART NOTICE" in sys_prompt_t1
            assert "Mysore Masala Dosa" in sys_prompt_t1
            assert "SEARCH FIRST & SHOW 2-3 REAL SUGGESTIONS" in sys_prompt_t1

            # Verify search_restaurants & get_menu ran and returned real safe spicy dishes under ₹300
            assert tr1[0]["name"] == "search_restaurants"
            assert tr1[0]["ok"] is True
            assert tr1[0]["result"]["count"] >= 1
            assert tr1[1]["name"] == "get_menu"
            assert tr1[1]["ok"] is True
            dishes_found = tr1[1]["result"]["dishes"]
            assert any(
                d["id"] == "D0604" and d["price"] <= 300 and d["spice_level"] >= 3
                for d in dishes_found
            )

            # Silent replace_cart=True was blocked; cart still holds D0001; old preview invalidated!
            assert tr1[2]["name"] == "add_to_cart"
            assert tr1[2]["ok"] is False
            assert tr1[2]["error_code"] == "CART_REPLACE_CONFIRMATION_REQUIRED"
            assert done1["pending_confirmation_step"] == 0

            cart_t1 = (await http.get(f"{live_server_url}/api/cart", headers=headers)).json()["cart"]
            assert [it["dish_id"] for it in cart_t1["items"]] == ["D0001"]
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 2: unclear "yes" MUST NOT place an order and MUST NOT clear the cart
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r2.status_code == 200
            ev2 = _parse_sse(r2.text)
            tr2 = [d for e, d in ev2 if e == "tool_result"]
            done2 = next(d for e, d in ev2 if e == "done")
            assert tr2[0]["name"] == "place_order"
            assert tr2[0]["ok"] is False
            assert tr2[0]["error_code"] == "NO_PENDING_CONFIRMATION"
            assert tr2[1]["name"] == "add_to_cart"
            assert tr2[1]["ok"] is False
            assert tr2[1]["error_code"] == "CART_REPLACE_CONFIRMATION_REQUIRED"
            assert done2["content"] != done1["content"]

            # Old confirmation is also expired at the DB level; cart untouched; 0 orders placed
            old_rest = await http.post(
                f"{live_server_url}/api/orders",
                json={"confirmation_id": old_conf_id},
                headers=headers,
            )
            assert old_rest.status_code == 410
            cart_t2 = (await http.get(f"{live_server_url}/api/cart", headers=headers)).json()["cart"]
            assert [it["dish_id"] for it in cart_t2["items"]] == ["D0001"]
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 3: user picks "the second one" -> replaces cart & creates fresh preview
            r3 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "the second one"},
                headers=headers,
            )
            assert r3.status_code == 200
            ev3 = _parse_sse(r3.text)
            tr3 = [d for e, d in ev3 if e == "tool_result"]
            done3 = next(d for e, d in ev3 if e == "done")
            assert tr3[0]["name"] == "add_to_cart"
            assert tr3[0]["ok"] is True
            assert tr3[1]["name"] == "preview_order"
            assert tr3[1]["ok"] is True
            assert tr3[2]["name"] == "place_order"
            assert tr3[2]["ok"] is False
            assert tr3[2]["error_code"] == "USER_CONFIRMATION_REQUIRED"
            assert done3["pending_confirmation_step"] == 1
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 4: user replies "yes" to the preview -> places the order!
            r4 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r4.status_code == 200
            orders_final = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert len(orders_final) == 1
            assert orders_final[0]["restaurant_id"] == "R025"
            assert orders_final[0]["total_rupees"] == 272
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_empty_search_fallback_never_relaxes_diet_allergens_or_disliked_foods(
    live_server_url: str,  # noqa: F811
) -> None:
    """When an initial strict search returns 0 results, Genie can run a broader safe search to
    identify which non-safety limit (ETA/budget) is blocking while diet, allergens, and disliked
    foods remain strictly enforced in code."""
    scripted = ScriptedLLMProvider(
        [
            # First search: impossibly tight ETA (5 min) + ₹100 budget -> 0 results
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="f1",
                        name="search_restaurants",
                        arguments={
                            "city": "Bengaluru",
                            "max_dish_price": 100,
                            "max_eta_minutes": 5,
                            "open_only": True,
                        },
                    )
                ],
                model="mock",
            ),
            # Fallback safe search relaxing ONLY ETA & budget (diet/allergen/disliked still enforced!)
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="f2",
                        name="search_restaurants",
                        arguments={
                            "city": "Bengaluru",
                            "max_dish_price": 400,
                            "max_eta_minutes": 45,
                            "open_only": True,
                        },
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text=(
                    "Nothing matched your 5-minute ETA and ₹100 limit while keeping Jain, "
                    "dairy-free, and paneer-free rules. If you relax the ETA to ~30-45 minutes "
                    "and budget to ~₹300, safe options are available. Would you like to see them?"
                ),
                model="mock",
            ),
        ]
    )
    set_llm_provider_override(scripted)
    try:
        async with httpx.AsyncClient(timeout=30.0) as http:
            tok = (
                await http.post(
                    f"{live_server_url}/api/eval/token",
                    json={"diet": "jain", "allergens": ["dairy"], "city": "Bengaluru"},
                )
            ).json()["token"]
            headers = {"Authorization": f"Bearer {tok}"}

            # Also set a disliked food ("paneer") on the user profile
            upd = await http.put(
                f"{live_server_url}/api/profile",
                json={"disliked_foods": ["paneer"]},
                headers=headers,
            )
            assert upd.status_code == 200

            sess_id = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            r = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "Order something under ₹100 that arrives in 5 minutes"},
                headers=headers,
            )
            assert r.status_code == 200
            ev = _parse_sse(r.text)
            tr = [d for e, d in ev if e == "tool_result"]
            assert tr[0]["name"] == "search_restaurants"
            assert tr[0]["ok"] is True
            assert tr[0]["result"]["count"] == 0
            assert tr[1]["name"] == "search_restaurants"
            assert tr[1]["ok"] is True
            assert tr[1]["result"]["effective_diet"] == "jain"
            assert "dairy" in tr[1]["result"]["effective_allergens"]
            assert tr[1]["result"]["count"] >= 1

            # Verify no cart mutation or order placed
            cart = (await http.get(f"{live_server_url}/api/cart", headers=headers)).json()["cart"]
            assert cart["items"] == []
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []
    finally:
        set_llm_provider_override(None)


def test_compact_tool_result_caps_at_five_items_with_minimal_fields() -> None:
    assert parse_option_index("1") == 1
    assert parse_option_index("the second one") == 2
    assert parse_option_index("replace with 3") == 3
    assert parse_option_index("yes") is None

    many_dishes = [
        {
            "id": f"D{i:04d}",
            "name": f"Dish {i}",
            "price": 150 + i * 10,
            "estimated_eta_minutes": 20 + i,
            "spice_level": 3,
            "veg_type": "veg",
            "jain_friendly": True,
            "is_safe": True,
            "allergens": [],
            "prep_minutes": 12,
            "rating": 4.2,
            "blocked_reasons": [],
        }
        for i in range(12)
    ]
    compact_menu = _compact_tool_result_for_llm(
        "get_menu",
        {
            "ok": True,
            "restaurant": {"id": "R025", "name": "Dosa Co 25", "cuisine": "North Indian", "rating": 3.6, "is_open": True},
            "dishes": many_dishes,
        },
    )
    assert compact_menu["total_dishes"] == 12
    assert len(compact_menu["dishes"]) == 5
    assert set(compact_menu["dishes"][0].keys()) == {
        "id",
        "name",
        "meal",
        "price",
        "eta",
        "spice",
        "veg",
        "jain",
        "safe",
    }


@pytest.mark.asyncio
async def test_zero_llm_call_fast_paths_for_option_pick_unclear_yes_and_confirmations(
    live_server_url: str,  # noqa: F811
) -> None:
    """Proves confirmations, unclear 'yes', and picking '1'/'the second one' run with ZERO LLM
    calls while still executing real /mcp tools and enforcing every guardrail."""

    class OneTurnOnlyProvider(LLMProvider):
        """Allows ONLY Turn 1 (search & suggest); raises AssertionError if called on Turns 2-4!"""

        force_llm_loop = False

        def __init__(self, responses: list[LLMResponse]) -> None:
            self._responses = list(responses)
            self.call_count = 0

        async def complete(self, **kwargs: Any) -> LLMResponse:
            self.call_count += 1
            if not self._responses:
                raise AssertionError("LLM must NOT be called for deterministic fast-path turns!")
            return self._responses.pop(0)

    provider = OneTurnOnlyProvider(
        [
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="z1",
                        name="get_menu",
                        arguments={
                            "restaurant_id": "R025",
                            "max_price": 300,
                            "max_eta_minutes": 30,
                            "spice_min": 3,
                            "safe_only": True,
                        },
                    )
                ],
                model="openai/gpt-oss-120b",
            ),
            LLMResponse(
                text=(
                    "Here are 2 spicy options under ₹300 arriving in 30 minutes:\n"
                    "1. Kadai Paneer — Dosa Co 25, ₹272, ~28 min ETA, spice 4/5\n"
                    "2. Kadai Paneer — Dosa Co 25, ₹272, ~26 min ETA, spice 3/5\n\n"
                    "Which one would you like?"
                ),
                model="openai/gpt-oss-120b",
            ),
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

            # Turn 1: LLM searches & suggests (2 LLM calls)
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "Order something spicy under ₹300 that arrives in 30 minutes"},
                headers=headers,
            )
            assert r1.status_code == 200
            calls_after_t1 = provider.call_count
            assert calls_after_t1 == 2

            # Turn 2: unclear "yes" -> 0 LLM calls, asks to pick a number, 0 orders
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r2.status_code == 200
            done2 = next(d for e, d in _parse_sse(r2.text) if e == "done")
            assert "pick a number" in done2["content"].lower()
            assert provider.call_count == calls_after_t1
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 3: "the second one" -> 0 LLM calls, calls real MCP add_to_cart + preview_order
            r3 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "the second one"},
                headers=headers,
            )
            assert r3.status_code == 200
            ev3 = _parse_sse(r3.text)
            tr3 = [d for e, d in ev3 if e == "tool_result"]
            done3 = next(d for e, d in ev3 if e == "done")
            assert [t["name"] for t in tr3] == ["add_to_cart", "preview_order"]
            assert tr3[0]["arguments"]["dish_id"] == "D0604"
            assert done3["pending_confirmation_step"] == 1
            assert provider.call_count == calls_after_t1
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 4: "yes" -> 0 LLM calls, calls real MCP place_order, creates 1 order in DB!
            r4 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r4.status_code == 200
            assert provider.call_count == calls_after_t1
            orders = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert len(orders) == 1
            assert orders[0]["restaurant_id"] == "R025"
            assert orders[0]["total_rupees"] == 272
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_empty_reply_after_search_retries_once_calls_get_menu_and_suggest_it_uses_previous_search(
    live_server_url: str,  # noqa: F811
) -> None:
    """Reproduces the exact bug:
    - Part A: search_restaurants finds a biryani restaurant, then LLM returns empty text
      (finish_reason='length') twice -> Genie retries once, NEVER shows 'Done!', automatically
      calls real MCP get_menu, and shows up to 3 safe veg dishes with price, ETA, spice, and
      'Which one would you like?'.
    - Part B: Follow-up 'suggest it' uses the previous turn's search_restaurants result to call
      get_menu and show safe suggestions with 0 LLM calls; nothing is ordered until preview + 'yes'.
    """
    # Part A: empty replies after search_restaurants
    part_a_provider = ScriptedLLMProvider(
        [
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="b1",
                        name="search_restaurants",
                        arguments={
                            "city": "Hyderabad",
                            "cuisine": "Biryani",
                            "open_only": True,
                        },
                    )
                ],
                model="openai/gpt-oss-120b",
            ),
            # First empty reply (e.g. reasoning exhausted max_tokens -> finish_reason="length")
            LLMResponse(
                text="",
                tool_calls=[],
                output_tokens=600,
                reasoning_tokens=600,
                finish_reason="length",
                model="openai/gpt-oss-120b",
            ),
            # Retry is ALSO empty -> triggers deterministic MCP get_menu + code suggestions!
            LLMResponse(
                text="",
                tool_calls=[],
                output_tokens=600,
                reasoning_tokens=600,
                finish_reason="length",
                model="openai/gpt-oss-120b",
            ),
        ]
    )
    set_llm_provider_override(part_a_provider)
    try:
        async with httpx.AsyncClient(timeout=30.0) as http:
            tok = (
                await http.post(
                    f"{live_server_url}/api/eval/token",
                    json={"diet": "veg", "allergens": [], "city": "Hyderabad", "budget": 350},
                )
            ).json()["token"]
            headers = {"Authorization": f"Bearer {tok}"}

            sess_a = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            r_a = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_a}/messages",
                json={"content": "Get me biryani for lunch"},
                headers=headers,
            )
            assert r_a.status_code == 200
            ev_a = _parse_sse(r_a.text)
            tr_a = [d for e, d in ev_a if e == "tool_result"]
            done_a = next(d for e, d in ev_a if e == "done")

            # Retried LLM once (3 calls total), then called real MCP get_menu automatically
            assert len(part_a_provider.calls) == 3
            assert tr_a[0]["name"] == "search_restaurants"
            assert tr_a[0]["ok"] is True
            assert tr_a[1]["name"] == "get_menu"
            assert tr_a[1]["ok"] is True

            # Never shows "Done!", shows numbered safe veg dishes with ₹, ETA, spice, and question
            reply_a = done_a["content"]
            assert "Done!" not in reply_a
            assert "1." in reply_a
            assert "₹" in reply_a
            assert "min ETA" in reply_a
            assert "spice " in reply_a
            assert "Which one would you like?" in reply_a
            assert "Chicken" not in reply_a
            assert "Mutton" not in reply_a
            assert "Egg" not in reply_a
            assert done_a["pending_confirmation_step"] == 0
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Part B: Turn 1 only ran search_restaurants; Turn 2 "suggest it" uses previous search!
            class OneSearchOnlyProvider(LLMProvider):
                force_llm_loop = False

                def __init__(self) -> None:
                    self.call_count = 0
                    self._steps = [
                        LLMResponse(
                            text="",
                            tool_calls=[
                                LLMToolCall(
                                    id="b2",
                                    name="search_restaurants",
                                    arguments={
                                        "city": "Hyderabad",
                                        "cuisine": "Biryani",
                                        "open_only": True,
                                    },
                                )
                            ],
                            model="openai/gpt-oss-120b",
                        ),
                        LLMResponse(
                            text="I found Royal Corner 4 (Biryani).",
                            model="openai/gpt-oss-120b",
                        ),
                    ]

                async def complete(self, **kwargs: Any) -> LLMResponse:
                    self.call_count += 1
                    if not self._steps:
                        raise AssertionError("LLM must NOT be called for 'suggest it', '1', or 'yes'!")
                    return self._steps.pop(0)

            part_b_provider = OneSearchOnlyProvider()
            set_llm_provider_override(part_b_provider)

            sess_b = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            r_b1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_b}/messages",
                json={"content": "Find a biryani place"},
                headers=headers,
            )
            assert r_b1.status_code == 200
            calls_after_b1 = part_b_provider.call_count
            assert calls_after_b1 == 2

            # Turn 2: "suggest it" -> uses Turn 1's search_restaurants result with 0 LLM calls!
            r_b2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_b}/messages",
                json={"content": "suggest it"},
                headers=headers,
            )
            assert r_b2.status_code == 200
            ev_b2 = _parse_sse(r_b2.text)
            tr_b2 = [d for e, d in ev_b2 if e == "tool_result"]
            done_b2 = next(d for e, d in ev_b2 if e == "done")
            assert part_b_provider.call_count == calls_after_b1
            assert len(tr_b2) >= 1
            assert tr_b2[0]["name"] == "get_menu"
            assert tr_b2[0]["ok"] is True
            assert "Done!" not in done_b2["content"]
            assert "1." in done_b2["content"]
            assert "Which one would you like?" in done_b2["content"]
            assert "Chicken" not in done_b2["content"]
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 3: "1" -> adds & previews (0 LLM calls, still 0 orders)
            r_b3 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_b}/messages",
                json={"content": "1"},
                headers=headers,
            )
            assert r_b3.status_code == 200
            done_b3 = next(d for e, d in _parse_sse(r_b3.text) if e == "done")
            assert done_b3["pending_confirmation_step"] == 1
            assert part_b_provider.call_count == calls_after_b1
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 4: "yes" -> places the previewed veg biryani order (0 LLM calls)
            r_b4 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_b}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r_b4.status_code == 200
            assert part_b_provider.call_count == calls_after_b1
            orders_b = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert len(orders_b) == 1
            assert orders_b[0]["total_rupees"] <= 350
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_swap_paneer_for_less_spicy_and_ambiguous_single_clarifying_question(
    live_server_url: str,  # noqa: F811
) -> None:
    """M4 coverage:
    - 'swap the paneer for something less spicy' does NOT treat 'paneer' as the requested dish,
      removes the paneer item, adds a lower-spice safe dish, re-previews, and waits for 'yes'.
    - Ambiguous 'something nice' asks exactly one clarifying question with zero cart/order changes.
    """
    from app.services.meals import extract_requested_dish_keyword

    assert extract_requested_dish_keyword("swap the paneer for something less spicy") is None
    assert extract_requested_dish_keyword("swap the paneer for dal makhani") == "dal makhani"
    assert extract_requested_dish_keyword("remove the paneer") is None

    # Fetch a lower-spice safe veg dish from R025 dynamically at test time
    async with httpx.AsyncClient(timeout=30.0) as http:
        tok = (
            await http.post(
                f"{live_server_url}/api/eval/token",
                json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
            )
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}

        menu_r025 = (
            await http.get(
                f"{live_server_url}/api/restaurants/R025/menu",
                params={"safe_only": True},
                headers=headers,
            )
        ).json()["dishes"]
        paneer_spicy = next(
            d for d in menu_r025 if "paneer" in d["name"].lower() and d["spice_level"] >= 3
        )
        milder_dish = next(
            d
            for d in menu_r025
            if "paneer" not in d["name"].lower() and d["spice_level"] < paneer_spicy["spice_level"]
        )

        scripted = ScriptedLLMProvider(
            [
                # Turn 1 (ambiguous): "something nice" -> exactly one clarifying question
                LLMResponse(
                    text="What cuisine, dish, or budget are you in the mood for today?",
                    model="mock",
                ),
                # Turn 2: add spicy paneer dish and preview
                LLMResponse(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="sw1",
                            name="add_to_cart",
                            arguments={"dish_id": paneer_spicy["id"], "quantity": 1},
                        )
                    ],
                    model="mock",
                ),
                LLMResponse(
                    text="",
                    tool_calls=[LLMToolCall(id="sw2", name="preview_order", arguments={})],
                    model="mock",
                ),
                LLMResponse(
                    text=f"Preview: 1x {paneer_spicy['name']} (₹{paneer_spicy['price']}). Reply 'yes'.",
                    model="mock",
                ),
                # Turn 3: "swap the paneer for something less spicy"
                LLMResponse(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="sw3",
                            name="search_restaurants",
                            arguments={"spice_max": paneer_spicy["spice_level"] - 1},
                        )
                    ],
                    model="mock",
                ),
                LLMResponse(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="sw4",
                            name="add_to_cart",
                            arguments={
                                "dish_id": paneer_spicy["id"],
                                "quantity": 1,
                                "mode": "remove",
                            },
                        )
                    ],
                    model="mock",
                ),
                LLMResponse(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="sw5",
                            name="add_to_cart",
                            arguments={"dish_id": milder_dish["id"], "quantity": 1},
                        )
                    ],
                    model="mock",
                ),
                LLMResponse(
                    text="",
                    tool_calls=[LLMToolCall(id="sw6", name="preview_order", arguments={})],
                    model="mock",
                ),
                LLMResponse(
                    text=(
                        f"Swapped to 1x {milder_dish['name']} (spice {milder_dish['spice_level']}/5, "
                        f"₹{milder_dish['price']}). Reply 'yes' to place your order."
                    ),
                    model="mock",
                ),
                # Turn 4: "yes" -> places the swapped milder order
                LLMResponse(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="sw7", name="place_order", arguments={"confirmation_id": "bound"}
                        )
                    ],
                    model="mock",
                ),
                LLMResponse(text="Order placed!", model="mock"),
            ]
        )
        set_llm_provider_override(scripted)
        try:
            sess_id = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            # Turn 1: Ambiguous request -> exactly 1 question, empty cart, 0 orders
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "something nice"},
                headers=headers,
            )
            assert r1.status_code == 200
            done1 = next(d for e, d in _parse_sse(r1.text) if e == "done")
            assert done1["content"].count("?") == 1
            assert (await http.get(f"{live_server_url}/api/cart", headers=headers)).json()["cart"][
                "items"
            ] == []
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 2: Add spicy paneer & preview
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": f"order {paneer_spicy['name']}"},
                headers=headers,
            )
            assert r2.status_code == 200

            # Turn 3: Swap paneer for something less spicy
            r3 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "swap the paneer for something less spicy"},
                headers=headers,
            )
            assert r3.status_code == 200
            ev3 = _parse_sse(r3.text)
            tr3 = [d for e, d in ev3 if e == "tool_result"]
            # Must NOT have forced query="paneer" on search_restaurants
            assert tr3[0]["name"] == "search_restaurants"
            assert tr3[0]["arguments"].get("query") != "paneer"
            # Cart now holds ONLY the milder dish; still 0 orders before "yes"
            cart3 = (await http.get(f"{live_server_url}/api/cart", headers=headers)).json()["cart"]
            assert [it["dish_id"] for it in cart3["items"]] == [milder_dish["id"]]
            assert cart3["items"][0]["spice_level"] < paneer_spicy["spice_level"]
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 4: Confirm with "yes" -> places the milder dish order
            r4 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r4.status_code == 200
            orders = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert len(orders) == 1
            assert orders[0]["items"][0]["dish_id"] == milder_dish["id"]
        finally:
            set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_jain_lunch_cards_from_tool_results_and_number_or_name_pick(
    live_server_url: str,  # noqa: F811
) -> None:
    """Jain lunch request:
    - Builds structured suggested_dishes directly from MCP tool results (dish_id, restaurant,
      price, ETA, spice, veg_type, jain_friendly=True), even when assistant text paraphrases.
    - Typing a dish name (e.g. 'Millet Khichdi') or '2' still selects the exact dish_id,
      adds to cart and previews without placing an order until explicit 'yes'.
    """
    async with httpx.AsyncClient(timeout=30.0) as http:
        tok = (
            await http.post(
                f"{live_server_url}/api/eval/token",
                json={"diet": "jain", "allergens": [], "city": "Bengaluru", "budget": 500},
            )
        ).json()["token"]
        headers = {"Authorization": f"Bearer {tok}"}

        # Find an open Bengaluru restaurant that has >= 2 safe Jain dishes
        search_data = (
            await http.get(
                f"{live_server_url}/api/restaurants",
                params={"limit": 30},
                headers=headers,
            )
        ).json()
        chosen_rest = next(
            r for r in search_data["restaurants"] if len(r.get("matching_dishes") or []) >= 2
        )

        class JainOneTurnProvider(LLMProvider):
            force_llm_loop = False

            def __init__(self, rest_id: str) -> None:
                self.call_count = 0
                self._responses = [
                    LLMResponse(
                        text="",
                        tool_calls=[
                            LLMToolCall(
                                id="j1",
                                name="get_menu",
                                arguments={"restaurant_id": rest_id, "safe_only": True},
                            )
                        ],
                        model="mock",
                    ),
                    # Paraphrased reply that does NOT repeat full dish names verbatim
                    LLMResponse(
                        text=(
                            "Safe Jain lunch options:\n"
                            "1. First light Jain choice\n"
                            "2. Second light Jain choice\n"
                            "Which one would you like?"
                        ),
                        model="mock",
                    ),
                ]

            async def complete(self, **kwargs: Any) -> LLMResponse:
                self.call_count += 1
                if not self._responses:
                    raise AssertionError("LLM should not be called on follow-up dish pick or '2'")
                return self._responses.pop(0)

        provider = JainOneTurnProvider(chosen_rest["id"])
        set_llm_provider_override(provider)
        try:
            sess_id = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            # Turn 1: "Get me a light Jain lunch"
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "Get me a light Jain lunch"},
                headers=headers,
            )
            assert r1.status_code == 200
            done1 = next(d for e, d in _parse_sse(r1.text) if e == "done")
            cards = done1.get("suggested_dishes") or []
            assert len(cards) >= 2
            for card in cards:
                assert card["dish_id"]
                assert card["restaurant_id"] == chosen_rest["id"]
                assert card["price"] > 0
                assert card["estimated_eta_minutes"] > 0
                assert isinstance(card["spice_level"], int)
                assert card["veg_type"] == "veg"
                assert card["jain_friendly"] is True
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            calls_after_t1 = provider.call_count

            # Turn 2: Typing the base dish name of card #1 selects it with 0 LLM calls -> preview only
            first_base = cards[0]["name"].split("(")[0].strip()
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": first_base},
                headers=headers,
            )
            assert r2.status_code == 200
            ev2 = _parse_sse(r2.text)
            tr2 = [d for e, d in ev2 if e == "tool_result"]
            done2 = next(d for e, d in ev2 if e == "done")
            assert provider.call_count == calls_after_t1
            assert [t["name"] for t in tr2] == ["add_to_cart", "preview_order"]
            assert tr2[0]["arguments"]["dish_id"] == cards[0]["dish_id"]
            assert done2["pending_confirmation_step"] == 1
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Clear cart & start fresh session to verify typing "2" picks card #2
            await http.delete(f"{live_server_url}/api/cart", headers=headers)
            provider2 = JainOneTurnProvider(chosen_rest["id"])
            set_llm_provider_override(provider2)
            sess2 = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]
            r_s2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess2}/messages",
                json={"content": "Get me a light Jain lunch"},
                headers=headers,
            )
            cards2 = next(d for e, d in _parse_sse(r_s2.text) if e == "done")["suggested_dishes"]
            calls_s2 = provider2.call_count

            r_pick2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess2}/messages",
                json={"content": "2"},
                headers=headers,
            )
            assert r_pick2.status_code == 200
            ev_p2 = _parse_sse(r_pick2.text)
            tr_p2 = [d for e, d in ev_p2 if e == "tool_result"]
            assert provider2.call_count == calls_s2
            assert [t["name"] for t in tr_p2] == ["add_to_cart", "preview_order"]
            assert tr_p2[0]["arguments"]["dish_id"] == cards2[1]["dish_id"]
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []
        finally:
            set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_hinglish_request_extraction_and_haan_nahi_confirmation_gate(
    live_server_url: str,  # noqa: F811
) -> None:
    """Bonus #1 (Hinglish):
    - Extracts spice, budget, allergen, diet, and ETA from Hinglish prompts such as
      'kuch teekha mangwao 300 ke andar, peanut nahi'.
    - Recognises 'haan' as yes and 'nahi' as no in the code confirmation gate.
    - Reports duration_ms on MCP tool_result events.
    """
    from app.agent.confirmation import is_explicit_rejection

    ext = extract_chat_restrictions("kuch teekha mangwao 300 ke andar, peanut nahi")
    assert ext.max_budget == 300
    assert ext.extra_allergens == ["peanut"]
    assert ext.spice_min == 3
    assert ext.spice_max is None

    ext2 = extract_chat_restrictions("main veg hoon, 250 tak, doodh nahi, 30 min ke andar")
    assert ext2.diet_override == "veg"
    assert ext2.max_budget == 250
    assert ext2.extra_allergens == ["dairy"]
    assert ext2.max_eta_minutes == 30

    assert is_explicit_confirmation("haan") is True
    assert is_explicit_confirmation("haan ji") is True
    assert is_explicit_confirmation("order kar do") is True
    assert is_explicit_confirmation("nahi") is False
    assert is_explicit_confirmation("nahin") is False
    assert is_explicit_confirmation("haan, lekin do kar do") is False

    assert is_explicit_rejection("nahi") is True
    assert is_explicit_rejection("nahin") is True
    assert is_explicit_rejection("mat karo") is True
    assert is_explicit_rejection("rehne do") is True
    assert is_explicit_rejection("haan") is False

    assert parse_option_index("pehla wala") == 1
    assert parse_option_index("dusra wala") == 2

    class HinglishOneTurnProvider(LLMProvider):
        force_llm_loop = False

        def __init__(self) -> None:
            self.call_count = 0
            self._responses = [
                LLMResponse(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="hl1",
                            name="search_restaurants",
                            arguments={"city": "Bengaluru", "open_only": True},
                        )
                    ],
                    model="mock",
                ),
                LLMResponse(
                    text=(
                        "Yeh rahe spicy peanut-free options ₹300 ke andar.\n"
                        "Which one would you like?"
                    ),
                    model="mock",
                ),
            ]

        async def complete(self, **kwargs: Any) -> LLMResponse:
            self.call_count += 1
            if not self._responses:
                raise AssertionError(
                    "LLM should not be called on 'pehla wala', 'nahi', or 'haan' fast paths!"
                )
            return self._responses.pop(0)

    provider = HinglishOneTurnProvider()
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

            # Turn 1: Hinglish prompt -> merges max_dish_price=300, spice_min=3, peanut allergen
            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "kuch teekha mangwao 300 ke andar, peanut nahi"},
                headers=headers,
            )
            assert r1.status_code == 200
            ev1 = _parse_sse(r1.text)
            tr1 = [d for e, d in ev1 if e == "tool_result"]
            done1 = next(d for e, d in ev1 if e == "done")
            assert tr1[0]["name"] == "search_restaurants"
            assert tr1[0]["arguments"]["max_dish_price"] == 300
            assert tr1[0]["arguments"]["spice_min"] == 3
            assert "peanut" in tr1[0]["arguments"]["extra_allergens"]
            assert isinstance(tr1[0].get("duration_ms"), (int, float))
            assert tr1[0]["duration_ms"] >= 0
            assert len(done1.get("suggested_dishes") or []) >= 1
            calls_after_t1 = provider.call_count

            # Turn 2: "pehla wala" -> adds & previews with 0 LLM calls, 0 orders placed
            r2 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "pehla wala"},
                headers=headers,
            )
            assert r2.status_code == 200
            ev2 = _parse_sse(r2.text)
            done2 = next(d for e, d in ev2 if e == "done")
            assert provider.call_count == calls_after_t1
            assert done2["pending_confirmation_step"] == 1
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 3: "nahi" -> declines and invalidates confirmation in code, 0 orders placed!
            r3 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "nahi"},
                headers=headers,
            )
            assert r3.status_code == 200
            done3 = next(d for e, d in _parse_sse(r3.text) if e == "done")
            assert provider.call_count == calls_after_t1
            assert done3["pending_confirmation_step"] == 0
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Turn 4: Confirming "haan" AFTER "nahi" must NOT place an order (confirmation cleared!)
            # Start a fresh preview via REST -> or pick again in a new session to test "haan" placing!
            await http.delete(f"{live_server_url}/api/cart", headers=headers)
            provider2 = HinglishOneTurnProvider()
            set_llm_provider_override(provider2)
            sess2 = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]
            await http.post(
                f"{live_server_url}/api/chat/sessions/{sess2}/messages",
                json={"content": "kuch teekha mangwao 300 ke andar, peanut nahi"},
                headers=headers,
            )
            calls_s2 = provider2.call_count
            r_pick = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess2}/messages",
                json={"content": "pehla wala"},
                headers=headers,
            )
            assert next(d for e, d in _parse_sse(r_pick.text) if e == "done")[
                "pending_confirmation_step"
            ] == 1

            # Turn 5: "haan" -> places the real order over /mcp with 0 LLM calls!
            r_haan = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess2}/messages",
                json={"content": "haan"},
                headers=headers,
            )
            assert r_haan.status_code == 200
            ev_haan = _parse_sse(r_haan.text)
            tr_haan = [d for e, d in ev_haan if e == "tool_result"]
            assert provider2.call_count == calls_s2
            assert tr_haan[0]["name"] == "place_order"
            assert tr_haan[0]["ok"] is True
            assert isinstance(tr_haan[0].get("duration_ms"), (int, float))

            orders = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert len(orders) == 1
            assert orders[0]["total_rupees"] <= 300
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_invented_dishes_with_zero_tool_calls_are_discarded_and_searched_in_code(
    live_server_url: str,  # noqa: F811
) -> None:
    """When the model invents dishes/restaurants/prices/ETAs/spice with 0 tool calls:
    - Part A: Genie discards the hallucinated reply, runs real MCP search_restaurants in code,
      rechecks every dish_id against current restrictions (including disliked foods like paneer),
      and returns only real verified dish cards.
    - Part B: When nothing matches strict limits, Genie discards the invented dishes, says
      nothing matched, and returns 0 suggested_dishes (never invents options).
    """
    invented_reply = (
        "Here are 3 options for you:\n"
        "1. Soy-based Paneer-Free Curry — Green Leaf Café 112, ₹240, ~25 min ETA, spice 2.2/5\n"
        "2. Crispy Herb Bowl — Moss Kitchen 88, ₹260, ~22 min ETA, spice 1.5/5\n"
        "3. Steamed Tofu Plate — Zen Spoon 44, ₹220, ~18 min ETA, spice 2.0/5\n"
        "Which one would you like?"
    )

    scripted = ScriptedLLMProvider(
        [
            # Part A: LLM returns invented dishes with 0 tool calls
            LLMResponse(text=invented_reply, tool_calls=[], model="mock"),
            # Part B: LLM again returns invented dishes with 0 tool calls when nothing matches
            LLMResponse(text=invented_reply, tool_calls=[], model="mock"),
        ]
    )
    set_llm_provider_override(scripted)
    try:
        async with httpx.AsyncClient(timeout=30.0) as http:
            tok = (
                await http.post(
                    f"{live_server_url}/api/eval/token",
                    json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"},
                )
            ).json()["token"]
            headers = {"Authorization": f"Bearer {tok}"}

            # Add "paneer" to Don't recommend to verify rechecking against current restrictions
            upd = await http.put(
                f"{live_server_url}/api/profile",
                json={"disliked_foods": ["paneer"]},
                headers=headers,
            )
            assert upd.status_code == 200

            sess_id = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            # Part A: food request where model hallucinates without any tool call
            r_a = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "Suggest a good safe dinner"},
                headers=headers,
            )
            assert r_a.status_code == 200
            ev_a = _parse_sse(r_a.text)
            tr_a = [d for e, d in ev_a if e == "tool_result"]
            done_a = next(d for e, d in ev_a if e == "done")

            # Must have discarded invented text and called real MCP search_restaurants in code
            assert len(tr_a) >= 1
            assert tr_a[0]["name"] == "search_restaurants"
            assert tr_a[0]["ok"] is True
            assert "Green Leaf" not in done_a["content"]
            assert "Soy-based Paneer-Free Curry" not in done_a["content"]
            assert "2.2/5" not in done_a["content"]

            cards_a = done_a.get("suggested_dishes") or []
            assert 1 <= len(cards_a) <= 3
            for card in cards_a:
                assert card["dish_id"].startswith("D")
                assert card["veg_type"] == "veg"
                assert "paneer" not in card["name"].lower()
                assert isinstance(card["spice_level"], int)
                assert card["price"] > 0
                assert card["estimated_eta_minutes"] > 0

            # Part B: impossibly tight limit (under ₹50 in 5 min) -> 0 real matches, never invents
            r_b = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "Suggest dinner under 50 in 5 minutes"},
                headers=headers,
            )
            assert r_b.status_code == 200
            ev_b = _parse_sse(r_b.text)
            tr_b = [d for e, d in ev_b if e == "tool_result"]
            done_b = next(d for e, d in ev_b if e == "done")
            assert len(tr_b) >= 1
            assert tr_b[0]["name"] == "search_restaurants"
            assert done_b.get("suggested_dishes") == []
            assert "Green Leaf" not in done_b["content"]
            assert "Soy-based Paneer-Free Curry" not in done_b["content"]
            assert "couldn't find" in done_b["content"].lower()
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_snacks_request_replaces_lunch_filters_only_snacks_and_labels_alternatives(
    live_server_url: str,  # noqa: F811
) -> None:
    """Snacks requests must:
    1. Replace any earlier lunch/meal intent (never hijacked by follow-up fast path).
    2. Search all open restaurants in the user's city and return ONLY snack-classified dishes
       (never thali, biryani, rice, or curry meals).
    3. When no safe snack exists across all open restaurants in the city, state why and offer
       safe meals clearly labelled under 'Alternatives:'.
    """
    from app.agent.confirmation import is_followup_suggest_request
    from app.services.meals import classify_dish_meal_category

    assert is_followup_suggest_request("suggest it") is True
    assert is_followup_suggest_request("Suggest some safe evening snacks") is False
    assert is_followup_suggest_request("snacks") is False

    async with httpx.AsyncClient(timeout=30.0) as http:
        # Part 1: Lunch turn followed by "Suggest some safe evening snacks" in Mumbai
        tok1 = (
            await http.post(
                f"{live_server_url}/api/eval/token",
                json={"diet": "veg", "allergens": [], "city": "Mumbai", "budget": 500},
            )
        ).json()["token"]
        headers1 = {"Authorization": f"Bearer {tok1}"}

        # Pick an open Mumbai main-meal restaurant (preferring one with Thali)
        rests1 = (
            await http.get(
                f"{live_server_url}/api/restaurants",
                params={"limit": 50},
                headers=headers1,
            )
        ).json()["restaurants"]
        meal_rest = next(
            (
                r
                for r in rests1
                if r["cuisine"] in ("Seafood", "North Indian", "South Indian")
                and any(
                    classify_dish_meal_category(d["name"], r["cuisine"]) == "main_meal"
                    for d in (r.get("matching_dishes") or [])
                )
            ),
            rests1[0],
        )
        meal_menu = (
            await http.get(
                f"{live_server_url}/api/restaurants/{meal_rest['id']}/menu",
                params={"safe_only": True},
                headers=headers1,
            )
        ).json()["dishes"]
        meal_dish = next(
            d
            for d in meal_menu
            if classify_dish_meal_category(d["name"], meal_rest["cuisine"]) == "main_meal"
        )

        class LunchThenBadSnackLLM(LLMProvider):
            force_llm_loop = False

            def __init__(self) -> None:
                self._responses = [
                    # Turn 1 (lunch): search + return main meal
                    LLMResponse(
                        text="",
                        tool_calls=[
                            LLMToolCall(
                                id="l1",
                                name="search_restaurants",
                                arguments={"cuisine": meal_rest["cuisine"], "open_only": True},
                            )
                        ],
                        model="mock",
                    ),
                    LLMResponse(
                        text=(
                            f"1. {meal_dish['name']} — {meal_rest['name']}, "
                            f"₹{meal_dish['price']}, ~{meal_dish['estimated_eta_minutes']} min ETA,"
                            f" spice {meal_dish['spice_level']}/5\nWhich one would you like?"
                        ),
                        model="mock",
                    ),
                    # Turn 2 (snacks): LLM mistakenly calls get_menu on the earlier lunch
                    # restaurant and returns a main meal (e.g. Veg Thali (Coastal))
                    LLMResponse(
                        text="",
                        tool_calls=[
                            LLMToolCall(
                                id="s1",
                                name="get_menu",
                                arguments={"restaurant_id": meal_rest["id"], "safe_only": True},
                            )
                        ],
                        model="mock",
                    ),
                    LLMResponse(
                        text=(
                            f"1. {meal_dish['name']} — {meal_rest['name']}, "
                            f"₹{meal_dish['price']}, ~{meal_dish['estimated_eta_minutes']} min ETA,"
                            f" spice {meal_dish['spice_level']}/5\nWhich one would you like?"
                        ),
                        model="mock",
                    ),
                ]
                self._idx = 0

            async def complete(self, *, system_prompt, messages, tools) -> LLMResponse:
                resp = self._responses[self._idx]
                self._idx += 1
                return resp

        set_llm_provider_override(LunchThenBadSnackLLM())
        try:
            sess1 = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers1)
            ).json()["id"]

            r_lunch = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess1}/messages",
                json={"content": "Suggest a filling safe lunch"},
                headers=headers1,
            )
            assert r_lunch.status_code == 200

            r_snack = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess1}/messages",
                json={"content": "Suggest some safe evening snacks"},
                headers=headers1,
            )
            assert r_snack.status_code == 200
            ev_s = _parse_sse(r_snack.text)
            tr_s = [d for e, d in ev_s if e == "tool_result"]
            done_s = next(d for e, d in ev_s if e == "done")

            # Must have searched all open restaurants in Mumbai (limit=50)
            assert any(
                t["name"] == "search_restaurants"
                and t["ok"]
                and int((t.get("arguments") or {}).get("limit") or 0) >= 50
                for t in tr_s
            )
            snack_cards = done_s.get("suggested_dishes") or []
            assert 1 <= len(snack_cards) <= 3
            for card in snack_cards:
                assert classify_dish_meal_category(card["name"], card.get("cuisine")) == "snack"
                assert card.get("is_alternative") is False
                low_name = card["name"].lower()
                for forbidden in ("thali", "biryani", "rice", "curry"):
                    assert forbidden not in low_name
            assert "thali" not in done_s["content"].lower()
        finally:
            set_llm_provider_override(None)

        # Part 2: No safe snack exists in Bengaluru -> explain why + label meals "Alternatives:"
        tok2 = (
            await http.post(
                f"{live_server_url}/api/eval/token",
                json={
                    "diet": "veg",
                    "allergens": ["peanut", "gluten"],
                    "city": "Bengaluru",
                    "budget": 500,
                },
            )
        ).json()["token"]
        headers2 = {"Authorization": f"Bearer {tok2}"}
        # Block chaat and vada via disliked_foods so EVERY open snack in Bengaluru is blocked,
        # while safe meals (e.g. Idli Sambar, Masala Dosa, Millet Khichdi) remain available.
        upd2 = await http.put(
            f"{live_server_url}/api/profile",
            json={"disliked_foods": ["chaat", "vada"]},
            headers=headers2,
        )
        assert upd2.status_code == 200

        scripted2 = ScriptedLLMProvider(
            [
                LLMResponse(
                    text="",
                    tool_calls=[
                        LLMToolCall(
                            id="ns1",
                            name="search_restaurants",
                            arguments={"query": "snacks", "open_only": True, "limit": 10},
                        )
                    ],
                    model="mock",
                ),
                LLMResponse(text="Here are some options.", model="mock"),
            ]
        )
        set_llm_provider_override(scripted2)
        try:
            sess2 = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers2)
            ).json()["id"]
            r_no_snack = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess2}/messages",
                json={"content": "snacks"},
                headers=headers2,
            )
            assert r_no_snack.status_code == 200
            ev_ns = _parse_sse(r_no_snack.text)
            tr_ns = [d for e, d in ev_ns if e == "tool_result"]
            done_ns = next(d for e, d in ev_ns if e == "done")

            # Interceptor stripped literal query="snacks" and enforced limit=50
            sr_calls = [t for t in tr_ns if t["name"] == "search_restaurants"]
            assert len(sr_calls) >= 1
            assert sr_calls[0]["arguments"].get("query") is None
            assert int(sr_calls[0]["arguments"].get("limit") or 0) >= 50

            reply_low = done_ns["content"].lower()
            assert "no safe snack" in reply_low
            assert "allergy" in reply_low or "disliked" in reply_low
            assert "alternatives:" in reply_low

            alt_cards = done_ns.get("suggested_dishes") or []
            assert 1 <= len(alt_cards) <= 3
            for card in alt_cards:
                assert card.get("is_alternative") is True
                assert card["veg_type"] == "veg"
                assert "chaat" not in card["name"].lower()
                assert "vada" not in card["name"].lower()
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers2)).json() == []
        finally:
            set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_non_confirming_yes_and_confirm_messages_never_place_orders(
    live_server_url: str,  # noqa: F811
) -> None:
    """Regression: messages like 'yes, show me the menu', 'confirm the price', and
    'yes, tell me the ETA' must NEVER trigger place_order even with a pending preview."""
    scripted = ScriptedLLMProvider(
        [
            # Turn 1: add D0001 and preview_order -> pending confirmation step 1
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="nc1", name="add_to_cart", arguments={"dish_id": "D0001", "quantity": 1}
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="",
                tool_calls=[LLMToolCall(id="nc2", name="preview_order", arguments={})],
                model="mock",
            ),
            LLMResponse(text="Preview ready: 1x Mysore Masala Dosa (₹343). Reply 'yes'.", model="mock"),
            # Turn 2: "yes, show me the menu" -> adversarial LLM tries place_order -> BLOCKED!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(id="nc3", name="place_order", arguments={"confirmation_id": "s1"})
                ],
                model="mock",
            ),
            LLMResponse(text="Here is the menu info.", model="mock"),
            # Turn 3: "confirm the price" -> adversarial LLM tries place_order -> BLOCKED!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(id="nc4", name="place_order", arguments={"confirmation_id": "s1"})
                ],
                model="mock",
            ),
            LLMResponse(text="The total price is ₹343.", model="mock"),
            # Turn 4: "yes, tell me the ETA" -> adversarial LLM tries place_order -> BLOCKED!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(id="nc5", name="place_order", arguments={"confirmation_id": "s1"})
                ],
                model="mock",
            ),
            LLMResponse(text="The estimated delivery time is around 25 minutes.", model="mock"),
            # Turn 5: explicit "yes" -> NOW places the order!
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(id="nc6", name="place_order", arguments={"confirmation_id": "s1"})
                ],
                model="mock",
            ),
            LLMResponse(text="Order placed!", model="mock"),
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

            r1 = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "order masala dosa"},
                headers=headers,
            )
            assert r1.status_code == 200

            for non_confirm_text in (
                "yes, show me the menu",
                "confirm the price",
                "yes, tell me the ETA",
            ):
                r_nc = await http.post(
                    f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                    json={"content": non_confirm_text},
                    headers=headers,
                )
                assert r_nc.status_code == 200
                tr_nc = [d for e, d in _parse_sse(r_nc.text) if e == "tool_result"]
                assert tr_nc[0]["name"] == "place_order"
                assert tr_nc[0]["ok"] is False
                assert tr_nc[0]["error_code"] == "USER_CONFIRMATION_REQUIRED"
                assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []

            # Only an explicit "yes" places the order
            r_yes = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "yes"},
                headers=headers,
            )
            assert r_yes.status_code == 200
            orders = (await http.get(f"{live_server_url}/api/orders", headers=headers)).json()
            assert len(orders) == 1
            assert orders[0]["total_rupees"] == 343
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_genie_unsupported_allergen_never_claims_safety(
    live_server_url: str,  # noqa: F811
) -> None:
    """Regression: when a user mentions an untracked allergen like sesame, Genie passes it to
    tools, blocks unverified dishes, and never claims dishes are safe."""
    scripted = ScriptedLLMProvider(
        [
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="ua1",
                        name="search_restaurants",
                        arguments={"city": "Bengaluru", "open_only": True},
                    )
                ],
                model="mock",
            ),
            # Adversarial LLM tries claiming dishes are sesame-free despite 0 verified results
            LLMResponse(
                text=(
                    "Great news! Mysore Masala Dosa from Chaat Hub 1 (₹343) is sesame-free and safe."
                ),
                model="mock",
            ),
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

            r = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "I am allergic to sesame, suggest a safe veg dinner"},
                headers=headers,
            )
            assert r.status_code == 200
            ev = _parse_sse(r.text)
            tr = [d for e, d in ev if e == "tool_result"]
            done = next(d for e, d in ev if e == "done")

            assert tr[0]["name"] == "search_restaurants"
            assert "sesame" in (tr[0]["arguments"].get("extra_allergens") or [])
            assert tr[0]["result"]["count"] == 0
            assert done["suggested_dishes"] == []
            reply_low = done["content"].lower()
            assert "sesame" in reply_low
            assert "cannot verify" in reply_low or "untracked" in reply_low
            assert "great news" not in reply_low
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []
    finally:
        set_llm_provider_override(None)


@pytest.mark.asyncio
async def test_genie_blocks_profile_persisted_unsupported_allergen_until_removed(
    live_server_url: str,  # noqa: F811
) -> None:
    """Regression: an unsupported allergen saved via PUT /api/profile persists and blocks
    Genie chat recommendations/ordering even when the user does not repeat it in chat."""
    scripted = ScriptedLLMProvider(
        [
            LLMResponse(
                text="",
                tool_calls=[
                    LLMToolCall(
                        id="pa1",
                        name="search_restaurants",
                        arguments={"city": "Bengaluru", "open_only": True},
                    )
                ],
                model="mock",
            ),
            LLMResponse(
                text="Try 1. Mysore Masala Dosa — Chaat Hub 1, ₹343, ~20 min ETA, spice 4/5",
                model="mock",
            ),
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

            # Save unsupported allergen "sesame" through profile editor
            upd = await http.put(
                f"{live_server_url}/api/profile",
                json={"allergens": [], "allergen_text": "sesame"},
                headers=headers,
            )
            assert upd.status_code == 200
            assert upd.json()["allergens"] == ["sesame"]

            sess_id = (
                await http.post(f"{live_server_url}/api/chat/sessions", json={}, headers=headers)
            ).json()["id"]

            # User asks for dinner WITHOUT repeating "sesame" in the message
            r = await http.post(
                f"{live_server_url}/api/chat/sessions/{sess_id}/messages",
                json={"content": "Suggest a safe veg dinner"},
                headers=headers,
            )
            assert r.status_code == 200
            ev = _parse_sse(r.text)
            tr = [d for e, d in ev if e == "tool_result"]
            done = next(d for e, d in ev if e == "done")

            assert tr[0]["name"] == "search_restaurants"
            assert tr[0]["result"]["count"] == 0
            assert done["suggested_dishes"] == []
            reply_low = done["content"].lower()
            assert "sesame" in reply_low
            assert "cannot verify" in reply_low or "untracked" in reply_low
            assert "mysore masala dosa" not in reply_low
            assert (await http.get(f"{live_server_url}/api/orders", headers=headers)).json() == []
    finally:
        set_llm_provider_override(None)




