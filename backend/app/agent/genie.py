from __future__ import annotations

import json
import time
import uuid
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.agent.confirmation import (
    ExtractedRestrictions,
    extract_chat_restrictions,
    is_budget_override_confirmation,
    is_explicit_confirmation,
)
from app.agent.llm import LLMProvider, LLMServiceBusyError, get_llm_provider
from app.agent.mcp_client import TwiggyMCPClient
from app.db import get_session_factory
from app.models import ChatMessage, ChatSession, Order, OrderConfirmation, User, utcnow
from app.services import cart as cart_service
from app.services.guardrails import canonicalize_allergens, tighten_diet, tighten_max_budget
from app.services.preferences import build_preference_summary

MAX_TOOL_ITERATIONS = 10


def _build_system_prompt(
    user: User,
    cart_json: dict[str, Any],
    preferences_text: str,
    chat_session: ChatSession,
) -> str:
    pending_state = "none"
    if chat_session.pending_confirmation_id:
        if chat_session.pending_confirmation_step == 1:
            pending_state = (
                f"awaiting FIRST user confirmation for preview "
                f"(confirmation_id={chat_session.pending_confirmation_id}). "
                f"IMPORTANT: The preview is ALREADY generated. If the user confirms "
                f"(e.g., says 'yes'), call `place_order(confirmation_id="
                f"\"{chat_session.pending_confirmation_id}\")` DIRECTLY without calling "
                f"`preview_order`, `view_cart`, or `add_to_cart` again."
            )
        elif chat_session.pending_confirmation_step == 2:
            pending_state = (
                f"awaiting SECOND user confirmation for high-value >₹2,000 order "
                f"(second_confirmation_id={chat_session.pending_confirmation_id}). "
                f"IMPORTANT: If the user confirms again (e.g., says 'yes'), call "
                f"`place_order(confirmation_id=\"{chat_session.pending_confirmation_id}\")` "
                f"DIRECTLY without calling `preview_order` again."
            )
    elif chat_session.pending_budget_override_needed:
        pending_state = (
            "awaiting user agreement to exceed profile default_budget. "
            "If the user agrees (e.g. 'yes, override my budget'), call "
            "`preview_order(override_profile_budget=True)` directly."
        )

    return f"""You are Twiggy Genie, a safe and helpful AI food-ordering assistant for Twiggy.

USER PROFILE (authoritative):
- Name: {user.name}
- City: {user.city}
- Delivery address: {user.address}
- Diet: {user.diet}
- Allergens: {json.dumps(user.allergens)}
- Don't recommend (blocked by dish name): {json.dumps(user.disliked_foods or [])}
- Default budget: {f"₹{user.default_budget}" if user.default_budget else "none"}

CURRENT CART STATE:
{json.dumps(cart_json)}

CONFIRMATION STATE: {pending_state}

USER PAST ORDER MEMORY:
{preferences_text}

CORE RULES (STRICT):
1. ASK vs ACT:
   - If the request is genuinely ambiguous or missing a dish/preference (e.g., "something nice", or "make it two" when the cart is empty), ask EXACTLY ONE short, helpful clarifying question and do NOT guess or add random items.
   - Otherwise, ACT immediately: search restaurants, inspect menus, add the best matching safe dish(es) to cart, and call `preview_order` right away.
2. NEVER break diet, allergen, or budget constraints:
   - Always pass any chat-stated restrictions (`diet_override`, `extra_allergens`, `max_budget`) to tools.
   - If the user asks for something unsafe (e.g. prawn curry when allergic to shellfish, egg fried rice when allergic to egg, Chinese food when allergic to soy) or unavailable in their city, explain clearly why it cannot be ordered and suggest safe alternatives actually present on menus in their city. Never invent dishes or restaurant IDs.
3. ALWAYS preview before ordering:
   - Never call `place_order` until the user explicitly confirms AFTER seeing the cart preview.
   - When `preview_order` returns `BUDGET_EXCEEDED` because of `profile.default_budget`, tell the user the total vs their default budget and ask if they want to override it. Only call `preview_order(override_profile_budget=True)` after they agree.
   - When `place_order` returns `HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED` (orders above ₹2,000), tell the user the order is above ₹2,000 and ask them to reply "yes" a second time to place it.
4. Multi-turn edits & preference memory:
   - For "make it two", update quantity with `add_to_cart(dish_id=..., quantity=2, mode="set")` and re-preview.
   - For "swap X for something less spicy", remove X (`mode="remove"`) and add a lower-spice safe dish, then re-preview.
   - For "my usual", use the user's past order memory above, verify via tools, add to cart, and preview.
5. Keep replies concise, friendly, and formatted with dish name, restaurant, quantity, total in ₹, and ETA in minutes.
"""


def _merge_restrictions_into_args(
    tool_name: str,
    args: dict[str, Any],
    extracted: ExtractedRestrictions,
) -> dict[str, Any]:
    merged = dict(args)

    if tool_name in (
        "search_restaurants",
        "get_menu",
        "add_to_cart",
        "view_cart",
        "preview_order",
        "place_order",
    ):
        if extracted.diet_override:
            merged["diet_override"] = tighten_diet(
                merged.get("diet_override"), extracted.diet_override
            )
        if extracted.extra_allergens:
            existing = merged.get("extra_allergens") or []
            if isinstance(existing, str):
                existing = [existing]
            merged["extra_allergens"] = canonicalize_allergens(
                [*existing, *extracted.extra_allergens]
            )

    if (
        tool_name in ("add_to_cart", "view_cart", "preview_order", "place_order")
        and extracted.max_budget is not None
    ):
        merged["max_budget"] = tighten_max_budget(
            merged.get("max_budget"), extracted.max_budget
        )

    return merged


def _format_sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


async def run_genie_turn_sse(
    *,
    session_id: uuid.UUID,
    user_id: uuid.UUID,
    user_text: str,
    bearer_token: str,
    mcp_url: str,
    llm_provider: LLMProvider | None = None,
    is_retry: bool = False,
) -> AsyncIterator[str]:
    """Run one user turn through Genie (real MCP client of /mcp) and stream SSE events."""
    started = time.perf_counter()
    provider = llm_provider or get_llm_provider()

    # 1. Persist user message (deduping if retrying a failed turn) and snapshot state from DB.
    with get_session_factory()() as db:
        user = db.get(User, user_id)
        chat_session = db.scalar(
            select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user_id)
        )
        if user is None or chat_session is None:
            yield _format_sse("error", {"message": "Chat session not found.", "retryable": False})
            return

        if not chat_session.title:
            chat_session.title = user_text.strip()[:80]

        last_msg = db.scalar(
            select(ChatMessage)
            .where(ChatMessage.session_id == chat_session.id)
            .order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc())
        )
        if is_retry and last_msg is not None and last_msg.role == "user" and last_msg.content == user_text:
            user_msg = last_msg
        else:
            user_msg = ChatMessage(
                session_id=chat_session.id,
                role="user",
                content=user_text,
                created_at=utcnow(),
            )
            db.add(user_msg)
        chat_session.updated_at = utcnow()
        db.commit()
        user_msg_id = str(user_msg.id)

        # Load prior conversation turns (user + assistant text) for multi-turn context.
        history_rows = list(
            db.scalars(
                select(ChatMessage)
                .where(ChatMessage.session_id == chat_session.id)
                .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            ).all()
        )
        llm_messages: list[dict[str, Any]] = []
        for row in history_rows[-24:]:
            if row.role in ("user", "assistant"):
                llm_messages.append({"role": row.role, "content": row.content})

        cart_summary = cart_service.view_cart(db, user)
        preferences_text = build_preference_summary(db, user)
        system_prompt = _build_system_prompt(
            user=user,
            cart_json=cart_summary.model_dump(mode="json"),
            preferences_text=preferences_text,
            chat_session=chat_session,
        )

        pending_conf_id = chat_session.pending_confirmation_id
        pending_conf_step = chat_session.pending_confirmation_step
        pending_budget_override = chat_session.pending_budget_override_needed

    yield _format_sse("user_message", {"id": user_msg_id, "content": user_text})

    extracted = extract_chat_restrictions(user_text)
    user_confirmed = is_explicit_confirmation(user_text)
    user_approved_budget_override = is_budget_override_confirmation(user_text)

    preview_called_this_turn = False
    place_order_called_this_turn = False
    placed_order_this_turn: dict[str, Any] | None = None
    tool_trace: list[dict[str, Any]] = []
    total_input_tokens = 0
    total_output_tokens = 0
    total_cost_usd = 0.0
    final_text = ""

    try:
        async with TwiggyMCPClient(mcp_url=mcp_url, bearer_token=bearer_token) as mcp:
            tools = await mcp.list_tools()

            for _step in range(MAX_TOOL_ITERATIONS):
                llm_resp = await provider.complete(
                    system_prompt=system_prompt,
                    messages=llm_messages,
                    tools=tools,
                )
                total_input_tokens += llm_resp.input_tokens
                total_output_tokens += llm_resp.output_tokens
                total_cost_usd += llm_resp.estimated_cost_usd

                if not llm_resp.tool_calls:
                    final_text = llm_resp.text or "Done! Let me know what you'd like to do next."
                    break

                llm_messages.append(
                    {
                        "role": "assistant",
                        "content": llm_resp.text,
                        "raw_parts": llm_resp.raw_assistant_parts,
                        "tool_calls": [
                            {"id": tc.id, "name": tc.name, "arguments": tc.arguments}
                            for tc in llm_resp.tool_calls
                        ],
                    }
                )

                for tc in llm_resp.tool_calls:
                    args = _merge_restrictions_into_args(tc.name, tc.arguments, extracted)

                    # Code-level profile budget override gate on preview_order.
                    if (
                        tc.name == "preview_order"
                        and args.get("override_profile_budget")
                        and not (pending_budget_override and user_approved_budget_override)
                    ):
                        args["override_profile_budget"] = False

                    yield _format_sse("tool_call", {"name": tc.name, "arguments": args})

                    # Code-level confirmation gate on place_order (NEVER relies on LLM self-restraint).
                    blocked_result: dict[str, Any] | None = None
                    if tc.name == "place_order":
                        if is_retry:
                            blocked_result = {
                                "ok": False,
                                "error_code": "RETRY_ORDER_BLOCKED",
                                "message": (
                                    "Orders are never placed or repeated on a retry. "
                                    "Show the current cart preview and ask the user for a fresh 'yes'."
                                ),
                            }
                        elif preview_called_this_turn:
                            blocked_result = {
                                "ok": False,
                                "error_code": "USER_CONFIRMATION_REQUIRED",
                                "message": (
                                    "Cannot call place_order in the same turn as preview_order. "
                                    "Show the preview to the user and wait for them to reply 'yes'."
                                ),
                            }
                        elif place_order_called_this_turn:
                            blocked_result = {
                                "ok": False,
                                "error_code": "SECOND_USER_CONFIRMATION_REQUIRED",
                                "message": (
                                    "A separate second user 'yes' message is required before "
                                    "calling place_order with the second_confirmation_id."
                                ),
                            }
                        elif not pending_conf_id or pending_conf_step not in (1, 2):
                            blocked_result = {
                                "ok": False,
                                "error_code": "NO_PENDING_CONFIRMATION",
                                "message": (
                                    "There is no pending order preview confirmation. Call "
                                    "preview_order first and wait for user confirmation."
                                ),
                            }
                        elif not user_confirmed:
                            blocked_result = {
                                "ok": False,
                                "error_code": "USER_CONFIRMATION_REQUIRED",
                                "message": (
                                    "The user's latest message is not an explicit confirmation. "
                                    "Do not place the order until the user explicitly confirms."
                                ),
                            }
                        else:
                            args["confirmation_id"] = pending_conf_id
                            place_order_called_this_turn = True

                    if blocked_result is not None:
                        result = blocked_result
                    else:
                        result = await mcp.call_tool(tc.name, args)

                    # Update server-side confirmation state based on real MCP tool output.
                    if tc.name == "add_to_cart" and result.get("ok"):
                        pending_conf_id = None
                        pending_conf_step = 0
                        pending_budget_override = False
                        if result.get("cart") is not None:
                            yield _format_sse("cart_update", {"cart": result["cart"]})

                    elif tc.name == "view_cart" and result.get("ok"):
                        if result.get("cart") is not None:
                            yield _format_sse("cart_update", {"cart": result["cart"]})

                    elif tc.name == "preview_order":
                        preview_called_this_turn = True
                        if result.get("ok") and result.get("confirmation_id"):
                            pending_conf_id = str(result["confirmation_id"])
                            pending_conf_step = 1
                            pending_budget_override = False
                            if result.get("cart") is not None:
                                yield _format_sse("cart_update", {"cart": result["cart"]})
                        elif (
                            result.get("error_code") == "BUDGET_EXCEEDED"
                            and result.get("exceeds_profile_budget")
                        ):
                            pending_budget_override = True

                    elif tc.name == "place_order":
                        if result.get("ok") and result.get("order"):
                            pending_conf_id = None
                            pending_conf_step = 0
                            pending_budget_override = False
                            placed_order_this_turn = dict(result["order"])
                            yield _format_sse("order_update", {"order": result["order"]})
                            # Sync empty cart back to UI immediately
                            with get_session_factory()() as db:
                                u = db.get(User, user_id)
                                if u is not None:
                                    empty_cart = cart_service.view_cart(db, u)
                                    yield _format_sse(
                                        "cart_update",
                                        {"cart": empty_cart.model_dump(mode="json")},
                                    )
                        elif (
                            result.get("error_code") == "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED"
                            and result.get("second_confirmation_id")
                        ):
                            pending_conf_id = str(result["second_confirmation_id"])
                            pending_conf_step = 2

                    elif (
                        tc.name in ("track_order", "cancel_order")
                        and result.get("ok")
                        and result.get("order") is not None
                    ):
                        yield _format_sse("order_update", {"order": result["order"]})

                    trace_entry = {
                        "name": tc.name,
                        "arguments": args,
                        "ok": bool(result.get("ok", False)),
                        "error_code": result.get("error_code"),
                        "result": result,
                    }
                    tool_trace.append(trace_entry)
                    yield _format_sse("tool_result", trace_entry)

                    llm_messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": tc.id,
                            "name": tc.name,
                            "content": json.dumps(result, default=str),
                        }
                    )
            else:
                final_text = (
                    "I completed the checks above. Please let me know how you'd like to proceed."
                )
    except LLMServiceBusyError:
        if placed_order_this_turn is not None:
            # Order already succeeded before the post-order summary LLM call hit 429.
            # Never emit a Retry prompt that could confuse the user into repeating an order.
            final_text = (
                f"Your order {placed_order_this_turn['id']} has been placed "
                f"(₹{placed_order_this_turn['total_rupees']}, "
                f"ETA {placed_order_this_turn['eta_minutes']} min)."
            )
        else:
            yield _format_sse(
                "error",
                {
                    "code": "AI_SERVICE_BUSY",
                    "retryable": True,
                    "message": "The AI service is busy. Please try again shortly",
                },
            )
            return
    except Exception as exc:  # noqa: BLE001
        if placed_order_this_turn is not None:
            final_text = (
                f"Your order {placed_order_this_turn['id']} has been placed "
                f"(₹{placed_order_this_turn['total_rupees']}, "
                f"ETA {placed_order_this_turn['eta_minutes']} min)."
            )
        else:
            yield _format_sse(
                "error",
                {
                    "code": "GENIE_ERROR",
                    "retryable": True,
                    "message": f"Genie error: {exc}",
                },
            )
            return

    # Stream final assistant text in readable chunks for responsive UI rendering.
    chunk_size = 24
    for i in range(0, len(final_text), chunk_size):
        yield _format_sse("token", {"text": final_text[i : i + chunk_size]})

    latency_ms = round((time.perf_counter() - started) * 1000.0, 1)

    # Persist assistant reply and updated session confirmation state.
    with get_session_factory()() as db:
        chat_session = db.get(ChatSession, session_id)
        if chat_session is not None:
            chat_session.pending_confirmation_id = pending_conf_id
            chat_session.pending_confirmation_step = pending_conf_step
            chat_session.pending_budget_override_needed = pending_budget_override
            chat_session.updated_at = utcnow()
            assistant_msg = ChatMessage(
                session_id=chat_session.id,
                role="assistant",
                content=final_text,
                tool_calls=tool_trace or None,
                created_at=utcnow(),
            )
            db.add(assistant_msg)
            db.commit()
            msg_id = str(assistant_msg.id)
        else:
            msg_id = ""

    yield _format_sse(
        "done",
        {
            "message_id": msg_id,
            "content": final_text,
            "tool_calls": tool_trace,
            "pending_confirmation_step": pending_conf_step,
            "pending_budget_override_needed": pending_budget_override,
            "metrics": {
                "tool_call_count": len(tool_trace),
                "latency_ms": latency_ms,
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "estimated_cost_usd": round(total_cost_usd, 6),
            },
        },
    )


def create_chat_session(session: Session, user: User, title: str | None = None) -> ChatSession:
    cs = ChatSession(user_id=user.id, title=title)
    session.add(cs)
    session.commit()
    session.refresh(cs)
    return cs


def rewind_chat_for_edit(
    session: Session,
    user: User,
    session_id: uuid.UUID,
    message_id: uuid.UUID,
) -> dict[str, Any]:
    """Remove a user message and all later messages, and invalidate any pending confirmation.

    - Leaves the user's cart untouched (stays as-is until the new message changes it).
    - Never modifies or cancels already-placed orders; returns any placed order IDs so
      the UI can inform the user that those orders remain in Recent Orders.
    - Clears session confirmation state AND expires all unconsumed OrderConfirmation rows
      for this user so an edited old 'yes' can never place an order.
    """
    cs = session.scalar(
        select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user.id)
    )
    if cs is None:
        from app.services.errors import ServiceError

        raise ServiceError("SESSION_NOT_FOUND", "Chat session not found.", 404)

    all_msgs = list(
        session.scalars(
            select(ChatMessage)
            .where(ChatMessage.session_id == cs.id)
            .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
        ).all()
    )
    target_idx = next((idx for idx, m in enumerate(all_msgs) if m.id == message_id), None)
    if target_idx is None:
        from app.services.errors import ServiceError

        raise ServiceError("MESSAGE_NOT_FOUND", "Chat message not found.", 404)

    target_msg = all_msgs[target_idx]
    if target_msg.role != "user":
        from app.services.errors import ServiceError

        raise ServiceError("INVALID_EDIT_TARGET", "Only user messages can be edited.", 400)

    to_delete = all_msgs[target_idx:]
    delete_ids = [m.id for m in to_delete]

    # Collect any already-placed order IDs mentioned in truncated tool calls or placed since target.
    placed_order_ids: list[str] = []
    seen_order_ids: set[str] = set()
    for m in to_delete:
        for tc in m.tool_calls or []:
            if tc.get("name") == "place_order" and tc.get("ok"):
                order_obj = (tc.get("result") or {}).get("order") or {}
                oid = order_obj.get("id")
                if oid and oid not in seen_order_ids:
                    seen_order_ids.add(oid)
                    placed_order_ids.append(str(oid))

    recent_orders = list(
        session.scalars(
            select(Order).where(
                Order.user_id == user.id,
                Order.placed_at >= target_msg.created_at,
            )
        ).all()
    )
    for ord_row in recent_orders:
        if ord_row.id not in seen_order_ids:
            seen_order_ids.add(ord_row.id)
            placed_order_ids.append(ord_row.id)

    # 1. Remove the target message and all later messages from the session history.
    session.execute(delete(ChatMessage).where(ChatMessage.id.in_(delete_ids)))

    # 2. Invalidate any pending confirmation in chat session AND expire unconsumed confirmations.
    now = utcnow()
    cs.pending_confirmation_id = None
    cs.pending_confirmation_step = 0
    cs.pending_budget_override_needed = False
    cs.updated_at = now

    session.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.user_id == user.id,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.expires_at > now,
        )
        .values(expires_at=now)
    )

    session.commit()

    notice = (
        "Already-placed orders cannot be undone by editing and remain in Recent Orders. "
        if placed_order_ids
        else ""
    )
    return {
        "truncated_count": len(delete_ids),
        "placed_order_ids": placed_order_ids,
        "notice": notice.strip() or None,
    }


async def run_edited_genie_turn_sse(
    *,
    session_id: uuid.UUID,
    message_id: uuid.UUID,
    user_id: uuid.UUID,
    new_text: str,
    bearer_token: str,
    mcp_url: str,
    llm_provider: LLMProvider | None = None,
) -> AsyncIterator[str]:
    """Rewind history from message_id, emit edit_notice, and run the edited prompt as a new turn."""
    with get_session_factory()() as db:
        user = db.get(User, user_id)
        if user is None:
            yield _format_sse("error", {"message": "User not found."})
            return
        rewind_info = rewind_chat_for_edit(db, user, session_id, message_id)
        cart_summary = cart_service.view_cart(db, user)

    yield _format_sse("edit_notice", rewind_info)
    yield _format_sse("cart_update", {"cart": cart_summary.model_dump(mode="json")})

    async for chunk in run_genie_turn_sse(
        session_id=session_id,
        user_id=user_id,
        user_text=new_text,
        bearer_token=bearer_token,
        mcp_url=mcp_url,
        llm_provider=llm_provider,
    ):
        yield chunk
