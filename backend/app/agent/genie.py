from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from collections import OrderedDict
from collections.abc import AsyncIterator
from typing import Any

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session, selectinload

from app.agent.confirmation import (
    ExtractedRestrictions,
    extract_chat_restrictions,
    is_budget_override_confirmation,
    is_cart_replace_confirmation,
    is_explicit_confirmation,
    is_explicit_rejection,
    is_followup_suggest_request,
    is_option_selection,
    parse_option_index,
)
from app.agent.llm import (
    LLMProvider,
    LLMProviderError,
    LLMServiceBusyError,
    get_llm_provider,
    retry_status_notifier,
)
from app.agent.mcp_client import TwiggyMCPClient
from app.db import get_session_factory
from app.models import (
    ChatMessage,
    ChatSession,
    Dish,
    Order,
    OrderConfirmation,
    Restaurant,
    User,
    utcnow,
)
from app.services import cart as cart_service
from app.services.geo import dish_eta_minutes, travel_minutes
from app.services.guardrails import (
    DATASET_ALLERGENS,
    canonicalize_allergens,
    check_dish_safety,
    find_unsupported_allergens,
    get_effective_restrictions,
    tighten_diet,
    tighten_max_budget,
)
from app.services.meals import (
    MealCategory,
    classify_cuisine_meal_category,
    classify_dish_meal_category,
    detect_requested_meal_category,
    extract_requested_dish_keyword,
)
from app.services.preferences import build_preference_summary

logger = logging.getLogger("twiggy.genie")

MAX_TOOL_ITERATIONS = 8
MAX_LLM_HISTORY_MESSAGES = 6
MAX_LLM_SEARCH_ITEMS = 5
_MAX_OLDER_MSG_CHARS = 450
_MAX_CACHED_TURNS = 200
# Remembers tool calls already executed for an in-flight/failed (session_id, user_msg_id)
# so clicking Retry continues without repeating any tool call that already ran.
_TURN_TOOL_CACHE: OrderedDict[tuple[str, str], list[dict[str, Any]]] = OrderedDict()


def _tool_signature(name: str, args: dict[str, Any]) -> str:
    return f"{name}:{json.dumps(args, sort_keys=True, default=str)}"


def _cache_turn_tool(turn_key: tuple[str, str], entry: dict[str, Any]) -> None:
    entries = _TURN_TOOL_CACHE.get(turn_key)
    if entries is None:
        entries = []
        _TURN_TOOL_CACHE[turn_key] = entries
    else:
        _TURN_TOOL_CACHE.move_to_end(turn_key)
    entries.append(entry)
    while len(_TURN_TOOL_CACHE) > _MAX_CACHED_TURNS:
        _TURN_TOOL_CACHE.popitem(last=False)


def _compact_cart_for_llm(cart_json: dict[str, Any]) -> dict[str, Any]:
    """Return a token-efficient view of cart state containing only fields needed by the LLM."""
    items = [
        {
            "dish_id": it.get("dish_id"),
            "name": it.get("dish_name"),
            "qty": it.get("quantity"),
            "price": it.get("line_total"),
        }
        for it in (cart_json.get("items") or [])
    ]
    out: dict[str, Any] = {
        "restaurant_id": cart_json.get("restaurant_id"),
        "restaurant": cart_json.get("restaurant_name"),
        "items": items,
        "total": cart_json.get("total_rupees", 0),
        "eta": cart_json.get("estimated_eta_minutes"),
        "diet": cart_json.get("effective_diet"),
        "allergens": cart_json.get("effective_allergens") or [],
    }
    if cart_json.get("effective_max_budget") is not None:
        out["max_budget"] = cart_json["effective_max_budget"]
    return out


def _compact_tool_result_for_llm(
    tool_name: str,
    result: dict[str, Any],
    *,
    preferred_meal: MealCategory | None = None,
    requested_dish: str | None = None,
    preferred_budget: int | None = None,
) -> dict[str, Any]:
    """Shrink MCP tool outputs before sending to the LLM (at most 5 items, minimal fields).

    Also classifies dishes/restaurants into main_meal / snack / dessert so lunch, dinner, and
    filling requests prioritize main meals first across all suitable restaurants, and surfaces
    up to 3 matching safe dishes per restaurant on search_restaurants.
    Full MCP responses are still preserved in tool_trace and SSE tool_result events.
    """
    compact: dict[str, Any] = {"ok": bool(result.get("ok", False))}
    for key in (
        "error_code",
        "message",
        "already_executed",
        "note",
        "confirmation_id",
        "second_confirmation_id",
        "requires_high_value_ack",
        "exceeds_profile_budget",
    ):
        if result.get(key) is not None and result.get(key) is not False:
            compact[key] = result[key]

    if tool_name == "search_restaurants":
        rests = list(result.get("restaurants") or [])
        compact["count"] = result.get("count", len(rests))
        if result.get("effective_diet"):
            compact["diet"] = result["effective_diet"]
        if result.get("effective_allergens"):
            compact["allergens"] = result["effective_allergens"]

        req_low = (requested_dish or "").strip().lower()

        def _rest_has_requested_dish(r: dict[str, Any]) -> bool:
            if not req_low:
                return False
            return any(
                req_low in str(d.get("name") or "").lower()
                for d in (r.get("matching_dishes") or [])
            )

        def _rest_has_meal_dish(r: dict[str, Any], target_meal: MealCategory) -> bool:
            rest_c = r.get("cuisine")
            return any(
                classify_dish_meal_category(str(d.get("name") or ""), rest_c) == target_meal
                for d in (r.get("matching_dishes") or [])
            )

        annotated = [
            (classify_cuisine_meal_category(r.get("cuisine")), _rest_has_requested_dish(r), r)
            for r in rests
        ]
        if req_low and any(item[1] for item in annotated):
            selected = [item for item in annotated if item[1]]
        elif preferred_meal is not None and annotated:
            matching_meal = [
                item
                for item in annotated
                if item[0] == preferred_meal or _rest_has_meal_dish(item[2], preferred_meal)
            ]
            if matching_meal:
                selected = matching_meal
            else:
                selected = annotated
                if preferred_meal == "main_meal":
                    compact["note"] = (
                        "No main-meal restaurants matched all constraints; only snack/dessert "
                        "options matched. Tell the user clearly that no main meal fits."
                    )
                elif preferred_meal == "snack":
                    compact["note"] = (
                        "No snack dishes appeared in these top matches. Check other open "
                        "restaurants' menus or tell the user why no safe snack fits and label "
                        "meals under Alternatives:."
                    )
        else:
            selected = annotated

        if preferred_budget is not None and selected:
            selected = sorted(
                selected,
                key=lambda item: (
                    0
                    if (
                        item[2].get("min_safe_dish_price") is not None
                        and int(item[2]["min_safe_dish_price"]) <= preferred_budget
                    )
                    else 1
                ),
            )

        compact_rests: list[dict[str, Any]] = []
        for meal_type, _has_req, r in selected[:MAX_LLM_SEARCH_ITEMS]:
            rest_cuisine = r.get("cuisine")
            raw_matched = list(r.get("matching_dishes") or [])
            if preferred_meal == "snack":
                snack_matched = [
                    d
                    for d in raw_matched
                    if classify_dish_meal_category(str(d.get("name") or ""), rest_cuisine)
                    == "snack"
                ]
                if snack_matched:
                    raw_matched = snack_matched
            matched_preview = [
                {
                    "id": d.get("dish_id") or d.get("id"),
                    "name": d.get("name"),
                    "price": d.get("price"),
                    "eta": d.get("estimated_eta_minutes"),
                    "spice": d.get("spice_level"),
                    "meal": classify_dish_meal_category(str(d.get("name") or ""), rest_cuisine),
                }
                for d in raw_matched[:3]
            ]
            row: dict[str, Any] = {
                "id": r.get("id"),
                "name": r.get("name"),
                "cuisine": rest_cuisine,
                "meal_type": meal_type,
                "rating": r.get("rating"),
                "eta": r.get("estimated_eta_minutes"),
                "min_price": r.get("min_safe_dish_price"),
                "matches": r.get("matching_dish_count"),
            }
            if matched_preview:
                row["matching_dishes"] = matched_preview
            compact_rests.append(row)
        compact["restaurants"] = compact_rests
        return compact

    if tool_name == "get_menu":
        rest = result.get("restaurant")
        rest_cuisine = rest.get("cuisine") if isinstance(rest, dict) else None
        if isinstance(rest, dict):
            compact["restaurant"] = {
                "id": rest.get("id"),
                "name": rest.get("name"),
                "cuisine": rest_cuisine,
                "rating": rest.get("rating"),
                "is_open": rest.get("is_open"),
            }
        dishes = list(result.get("dishes") or [])

        def _is_safe(d: dict[str, Any]) -> bool:
            return bool(d.get("is_safe_for_user", d.get("is_safe", True)))

        classified = [
            (
                classify_dish_meal_category(str(d.get("name") or ""), rest_cuisine),
                _is_safe(d),
                d,
            )
            for d in dishes
        ]
        classified.sort(
            key=lambda item: (
                0 if item[1] else 1,
                0 if (preferred_meal is not None and item[0] == preferred_meal) else 1,
                0
                if (
                    preferred_budget is not None
                    and item[2].get("price") is not None
                    and int(item[2]["price"]) <= preferred_budget
                )
                else 1,
                item[2].get("estimated_eta_minutes", 999),
                item[2].get("price", 99999),
                str(item[2].get("id", "")),
            )
        )

        if preferred_meal == "main_meal" and classified:
            safe_mains = [item for item in classified if item[1] and item[0] == "main_meal"]
            if safe_mains:
                chosen_items = safe_mains
            else:
                chosen_items = classified
                compact["no_main_meal_on_menu"] = True
                compact["note"] = (
                    "No safe main meal fits on this menu; check another suitable open restaurant "
                    "or tell the user clearly if only snacks/desserts fit."
                )
        elif preferred_meal == "snack" and classified:
            safe_snacks = [item for item in classified if item[1] and item[0] == "snack"]
            if safe_snacks:
                chosen_items = safe_snacks
            else:
                chosen_items = classified
                compact["no_snack_on_menu"] = True
                compact["note"] = (
                    "No safe snack fits on this menu; NEVER suggest thali, biryani, rice, or "
                    "curry meals as snacks. Check other open restaurants or label meals under "
                    "Alternatives: only if no safe snack exists anywhere in the city."
                )
        else:
            chosen_items = classified

        compact["total_dishes"] = len(dishes)
        compact_dishes: list[dict[str, Any]] = []
        for meal_cat, is_safe_flag, d in chosen_items[:MAX_LLM_SEARCH_ITEMS]:
            row: dict[str, Any] = {
                "id": d.get("id"),
                "name": d.get("name"),
                "meal": meal_cat,
                "price": d.get("price"),
                "eta": d.get("estimated_eta_minutes"),
                "spice": d.get("spice_level"),
                "veg": d.get("veg_type"),
                "jain": d.get("jain_friendly"),
                "safe": is_safe_flag,
            }
            if not is_safe_flag and d.get("blocked_reasons"):
                row["blocked"] = d["blocked_reasons"]
            compact_dishes.append(row)
        compact["dishes"] = compact_dishes
        return compact

    if result.get("cart") is not None and isinstance(result["cart"], dict):
        compact["cart"] = _compact_cart_for_llm(result["cart"])

    if result.get("order") is not None and isinstance(result["order"], dict):
        ord_obj = result["order"]
        compact["order"] = {
            "id": ord_obj.get("id"),
            "status": ord_obj.get("status"),
            "restaurant": ord_obj.get("restaurant_name"),
            "total": ord_obj.get("total_rupees"),
            "eta": ord_obj.get("eta_minutes"),
        }

    return compact


def _base_dish_name(name: str) -> str:
    """Normalize a dish name by stripping trailing portion suffixes like '(Regular)' or '(Large)'."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", (name or "").strip()).strip().lower()


def _collect_safe_dishes_from_trace(tool_calls: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Collect unique safe dishes by dish_id from successful get_menu and search_restaurants calls."""
    safe_dishes: list[dict[str, Any]] = []
    seen_dish_ids: set[str] = set()
    for tc in tool_calls:
        if not tc.get("ok"):
            continue
        res = tc.get("result") or {}
        if tc.get("name") == "get_menu":
            rest = res.get("restaurant") or {}
            if not rest.get("is_open", True):
                continue
            rest_id = rest.get("id")
            rest_name = rest.get("name") or rest_id or ""
            rest_cuisine = rest.get("cuisine") or ""
            for d in res.get("dishes") or []:
                if not d.get("is_safe_for_user", d.get("is_safe", True)):
                    continue
                did = str(d.get("id") or "")
                if not did or did in seen_dish_ids:
                    continue
                seen_dish_ids.add(did)
                safe_dishes.append(
                    {
                        "id": did,
                        "dish_id": did,
                        "name": d["name"],
                        "restaurant_id": rest_id,
                        "restaurant_name": rest_name,
                        "cuisine": rest_cuisine,
                        "price": d.get("price"),
                        "estimated_eta_minutes": d.get("estimated_eta_minutes"),
                        "spice_level": d.get("spice_level"),
                        "veg_type": d.get("veg_type"),
                        "jain_friendly": bool(d.get("jain_friendly", False)),
                        "meal": classify_dish_meal_category(str(d.get("name") or ""), rest_cuisine),
                    }
                )
        elif tc.get("name") == "search_restaurants":
            for rest in res.get("restaurants") or []:
                if not rest.get("is_open", True):
                    continue
                rest_id = rest.get("id")
                rest_name = rest.get("name") or rest_id or ""
                rest_cuisine = rest.get("cuisine") or ""
                for d in rest.get("matching_dishes") or []:
                    did = str(d.get("dish_id") or d.get("id") or "")
                    if not did or did in seen_dish_ids:
                        continue
                    seen_dish_ids.add(did)
                    safe_dishes.append(
                        {
                            "id": did,
                            "dish_id": did,
                            "name": d["name"],
                            "restaurant_id": rest_id,
                            "restaurant_name": rest_name,
                            "cuisine": rest_cuisine,
                            "price": d.get("price"),
                            "estimated_eta_minutes": d.get("estimated_eta_minutes"),
                            "spice_level": d.get("spice_level"),
                            "veg_type": d.get("veg_type"),
                            "jain_friendly": bool(d.get("jain_friendly", False)),
                            "meal": classify_dish_meal_category(
                                str(d.get("name") or ""), rest_cuisine
                            ),
                        }
                    )
    return safe_dishes


def _match_numbered_lines_to_dishes(
    content: str, safe_dishes: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Match numbered lines in assistant text back to exact safe MCP dishes (full or base name)."""
    numbered_lines: list[tuple[int, str]] = []
    for raw_line in (content or "").splitlines():
        m = re.match(r"^\s*(\d+)\.\s+(.+)$", raw_line)
        if m:
            numbered_lines.append((int(m.group(1)), m.group(2).strip()))
    if not numbered_lines:
        return []

    used_ids: set[str] = set()
    matched: list[dict[str, Any]] = []
    for _num, line_text in sorted(numbered_lines, key=lambda pair: pair[0]):
        line_low = line_text.lower()
        best_dish: dict[str, Any] | None = None
        best_score = -1
        for dish in safe_dishes:
            if dish["id"] in used_ids:
                continue
            name_low = str(dish["name"]).lower()
            base_low = _base_dish_name(str(dish["name"]))
            if name_low in line_low:
                score = len(name_low) + 10
            elif len(base_low) >= 3 and base_low in line_low:
                score = len(base_low)
            else:
                continue
            if dish.get("restaurant_name") and str(dish["restaurant_name"]).lower() in line_low:
                score += 20
            if dish.get("price") is not None and str(dish["price"]) in line_low:
                score += 10
            if dish.get("spice_level") is not None and f"{dish['spice_level']}/5" in line_low:
                score += 15
            if (
                dish.get("estimated_eta_minutes") is not None
                and f"{dish['estimated_eta_minutes']}" in line_low
            ):
                score += 10
            if score > best_score:
                best_score = score
                best_dish = dish
        if best_dish is not None:
            used_ids.add(best_dish["id"])
            matched.append(best_dish)
    return matched


def _looks_like_dish_or_menu_claim(text: str) -> bool:
    """Return True if assistant text appears to list/suggest dishes, prices, ETAs, or spice."""
    raw = (text or "").strip()
    if not raw:
        return False
    low = raw.lower()
    if re.search(r"(?m)^\s*1\.\s+.+\n\s*2\.\s+", raw):
        return True
    signals = 0
    if re.search(r"₹\s*\d|\b(?:rs\.?|inr)\s*\d", low):
        signals += 1
    if re.search(r"\bspice\s*\d|\b\d+(?:\.\d+)?\s*/\s*5\b", low):
        signals += 1
    if re.search(r"~\s*\d+\s*min|\b\d+\s*(?:min|mins|minutes?)\s*(?:eta|delivery)?\b", low):
        signals += 1
    if re.search(r"(?m)^\s*(?:\d+[.)]|[-*•])\s+\S+", raw):
        signals += 1
    if re.search(
        r"\b(?:curry|biryani|dosa|idli|thali|paneer|khichdi|noodles|salad|masala|tikka|"
        r"caf[eé]|kitchen|hub|corner|junction|darbar|bistro|restaurant)\b",
        low,
    ):
        signals += 1
    if signals >= 2:
        return True
    # Single strong dish-card signature (price + delimiter, ignoring thousands commas like ₹2,000)
    raw_no_num_commas = re.sub(r"(?<=\d),(?=\d)", "", raw)
    return bool(re.search(r"₹\s*\d", low) and re.search(r"[—–\-|,]", raw_no_num_commas))


def _is_food_search_request(
    user_text: str,
    *,
    requested_meal: MealCategory | None,
    requested_dish: str | None,
    extracted: ExtractedRestrictions,
    cart_had_items: bool,
) -> bool:
    """Return True when the user's message asks for food/dish suggestions (not ambiguous/meta)."""
    low = (user_text or "").strip().lower()
    if not low:
        return False
    if is_explicit_confirmation(user_text) or is_explicit_rejection(user_text):
        return False
    if parse_option_index(user_text) is not None:
        return False
    if any(
        k in low
        for k in (
            "my usual",
            "usual",
            "make it",
            "track",
            "cancel",
            "status",
            "view cart",
            "my cart",
            "how spicy",
            "something nice",
            "surprise me",
        )
    ):
        return False
    if requested_meal is not None or requested_dish is not None:
        return True
    if any(
        v
        for v in (
            extracted.diet_override,
            extracted.extra_allergens,
            extracted.max_budget,
            extracted.spice_min,
            extracted.spice_max,
            extracted.max_eta_minutes,
        )
    ):
        return True
    return bool(
        not cart_had_items
        and re.search(
            r"\b(?:suggest|recommend|find|hungry|craving|mangwao|khana|food|meal|dish|menu|ideas)\b",
            low,
        )
    )


def _recheck_suggested_dishes_in_db(
    user_id: uuid.UUID,
    dishes: list[dict[str, Any]],
    extracted: ExtractedRestrictions,
    *,
    enforce_profile_budget: bool = False,
) -> list[dict[str, Any]]:
    """Recheck every suggested dish_id against live DB state and all active restrictions.

    Guarantees Genie only ever surfaces dishes, restaurants, prices, ETAs, and spice levels
    that actually exist in the catalog, are from open restaurants in the user's city, and pass
    current diet, allergen, disliked-food, budget, spice, and ETA checks.
    """
    if not dishes:
        return []
    verified: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    with get_session_factory()() as db:
        user = db.get(User, user_id)
        if user is None:
            return []
        cart = cart_service.get_or_create_cart(db, user)
        eff_diet, eff_allergens, eff_max_budget = get_effective_restrictions(
            user,
            cart=cart,
            diet_override=extracted.diet_override,
            extra_allergens=extracted.extra_allergens,
            max_budget=extracted.max_budget,
        )
        budget_cap = (
            tighten_max_budget(eff_max_budget, user.default_budget)
            if enforce_profile_budget
            else eff_max_budget
        )
        for item in dishes:
            did = str(item.get("dish_id") or item.get("id") or "").strip()
            if not did or did in seen_ids:
                continue
            dish = db.get(Dish, did)
            if dish is None:
                continue
            rest = db.get(Restaurant, dish.restaurant_id)
            if rest is None or not rest.is_open:
                continue
            if rest.city.strip().lower() != user.city.strip().lower():
                continue
            if check_dish_safety(
                dish, eff_diet, eff_allergens, disliked_foods=user.disliked_foods
            ):
                continue
            if budget_cap is not None and dish.price > budget_cap:
                continue
            if extracted.spice_min is not None and dish.spice_level < extracted.spice_min:
                continue
            if extracted.spice_max is not None and dish.spice_level > extracted.spice_max:
                continue
            t_mins = travel_minutes(user.lat, user.lng, rest.lat, rest.lng)
            live_eta = dish_eta_minutes(dish.prep_minutes, t_mins)
            if extracted.max_eta_minutes is not None and live_eta > extracted.max_eta_minutes:
                continue
            seen_ids.add(dish.id)
            verified.append(
                {
                    "dish_id": dish.id,
                    "name": dish.name,
                    "restaurant_id": rest.id,
                    "restaurant_name": rest.name,
                    "cuisine": rest.cuisine,
                    "price": dish.price,
                    "estimated_eta_minutes": live_eta,
                    "spice_level": dish.spice_level,
                    "veg_type": dish.veg_type,
                    "jain_friendly": bool(dish.jain_friendly),
                    "is_alternative": bool(item.get("is_alternative", False)),
                }
            )
    return verified


def _find_open_snack_restaurants_in_db(
    user_id: uuid.UUID,
    extracted: ExtractedRestrictions,
) -> list[str]:
    """Return open restaurant IDs in the user's city that have at least one safe snack dish."""
    with get_session_factory()() as db:
        user = db.get(User, user_id)
        if user is None:
            return []
        cart = cart_service.get_or_create_cart(db, user)
        eff_diet, eff_allergens, eff_max_budget = get_effective_restrictions(
            user,
            cart=cart,
            diet_override=extracted.diet_override,
            extra_allergens=extracted.extra_allergens,
            max_budget=extracted.max_budget,
        )
        budget_cap = tighten_max_budget(eff_max_budget, user.default_budget)
        stmt = (
            select(Restaurant)
            .options(selectinload(Restaurant.dishes))
            .where(
                func.lower(Restaurant.city) == user.city.strip().lower(),
                Restaurant.is_open.is_(True),
            )
        )
        ranked: list[tuple[int, int, int, float, str]] = []
        for rest in db.scalars(stmt).all():
            t_mins = travel_minutes(user.lat, user.lng, rest.lat, rest.lng)
            best_eta = 999
            best_price = 99999
            has_safe_snack = False
            for dish in rest.dishes:
                if classify_dish_meal_category(dish.name, rest.cuisine) != "snack":
                    continue
                if check_dish_safety(
                    dish, eff_diet, eff_allergens, disliked_foods=user.disliked_foods
                ):
                    continue
                if budget_cap is not None and dish.price > budget_cap:
                    continue
                if extracted.spice_min is not None and dish.spice_level < extracted.spice_min:
                    continue
                if extracted.spice_max is not None and dish.spice_level > extracted.spice_max:
                    continue
                d_eta = dish_eta_minutes(dish.prep_minutes, t_mins)
                if extracted.max_eta_minutes is not None and d_eta > extracted.max_eta_minutes:
                    continue
                has_safe_snack = True
                best_eta = min(best_eta, d_eta)
                best_price = min(best_price, dish.price)
            if has_safe_snack:
                is_street = 0 if classify_cuisine_meal_category(rest.cuisine) == "snack" else 1
                ranked.append((is_street, best_eta, best_price, -rest.rating, rest.id))
        ranked.sort()
        return [rid for *_rest, rid in ranked]


def _diagnose_no_snack_reason_in_db(
    user_id: uuid.UUID,
    extracted: ExtractedRestrictions,
) -> tuple[str, str]:
    """Return (city, explanation) describing why no safe snack matched across open restaurants."""
    with get_session_factory()() as db:
        user = db.get(User, user_id)
        if user is None:
            return "your city", "your current restrictions"
        city = user.city
        cart = cart_service.get_or_create_cart(db, user)
        eff_diet, eff_allergens, eff_max_budget = get_effective_restrictions(
            user,
            cart=cart,
            diet_override=extracted.diet_override,
            extra_allergens=extracted.extra_allergens,
            max_budget=extracted.max_budget,
        )
        unsupported_allergens = find_unsupported_allergens(eff_allergens)
        if unsupported_allergens:
            supported = ", ".join(sorted(DATASET_ALLERGENS))
            return (
                city,
                (
                    f"your untracked {', '.join(unsupported_allergens)} allergy "
                    f"(our menu dataset only tracks {supported})"
                ),
            )
        budget_cap = tighten_max_budget(eff_max_budget, user.default_budget)
        stmt = (
            select(Restaurant)
            .options(selectinload(Restaurant.dishes))
            .where(func.lower(Restaurant.city) == city.strip().lower())
        )
        open_snacks = 0
        closed_snacks = 0
        diet_blocks = 0
        allergen_hits: set[str] = set()
        disliked_blocks = 0
        budget_blocks = 0
        eta_blocks = 0
        spice_blocks = 0

        for rest in db.scalars(stmt).all():
            t_mins = travel_minutes(user.lat, user.lng, rest.lat, rest.lng)
            for dish in rest.dishes:
                if classify_dish_meal_category(dish.name, rest.cuisine) != "snack":
                    continue
                if not rest.is_open:
                    closed_snacks += 1
                    continue
                open_snacks += 1
                violations = check_dish_safety(
                    dish, eff_diet, eff_allergens, disliked_foods=user.disliked_foods
                )
                for code, msg in violations:
                    v_low = f"{code} {msg}".lower()
                    if (
                        code == "DIET_VIOLATION"
                        or "diet" in v_low
                        or "jain" in v_low
                        or "vegetarian" in v_low
                    ):
                        diet_blocks += 1
                    elif (
                        code in ("ALLERGEN_VIOLATION", "ALLERGEN_DATA_MISSING", "UNSUPPORTED_ALLERGEN")
                        or "allergen" in v_low
                    ):
                        for alg in eff_allergens:
                            if alg in v_low:
                                allergen_hits.add(alg)
                    elif (
                        code == "DISLIKED_FOOD_BLOCKED"
                        or "disliked" in v_low
                        or "don't recommend" in v_low
                    ):
                        disliked_blocks += 1
                if not violations:
                    if budget_cap is not None and dish.price > budget_cap:
                        budget_blocks += 1
                    if (
                        extracted.max_eta_minutes is not None
                        and dish_eta_minutes(dish.prep_minutes, t_mins)
                        > extracted.max_eta_minutes
                    ):
                        eta_blocks += 1
                    if extracted.spice_min is not None and dish.spice_level < extracted.spice_min:
                        spice_blocks += 1
                    if extracted.spice_max is not None and dish.spice_level > extracted.spice_max:
                        spice_blocks += 1

        if open_snacks == 0:
            if closed_snacks > 0:
                return city, f"all restaurants serving snacks in {city} are currently closed"
            return city, f"no open restaurants in {city} currently list snack dishes"

        reasons: list[str] = []
        if diet_blocks > 0:
            reasons.append(f"your {eff_diet} diet")
        if allergen_hits:
            reasons.append(f"your {', '.join(sorted(allergen_hits))} allergy")
        if disliked_blocks > 0:
            reasons.append("your disliked-food filter")
        if budget_blocks > 0 and budget_cap is not None:
            reasons.append(f"your ₹{budget_cap} budget")
        if eta_blocks > 0 and extracted.max_eta_minutes is not None:
            reasons.append(f"your {extracted.max_eta_minutes}-minute ETA limit")
        if spice_blocks > 0:
            reasons.append("your spice level limit")
        if not reasons:
            return city, "your current diet, allergy, and filter limits"
        if len(reasons) == 1:
            return city, reasons[0]
        return city, f"{', '.join(reasons[:-1])} and {reasons[-1]}"


def _dedupe_and_sort_verified_dishes(
    dishes: list[dict[str, Any]],
    *,
    preferred_budget: int | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    ordered = sorted(
        dishes,
        key=lambda d: (
            0
            if (
                preferred_budget is not None
                and d.get("price") is not None
                and int(d["price"]) <= preferred_budget
            )
            else 1,
            int(d.get("estimated_eta_minutes") or 999),
            int(d.get("price") or 99999),
            str(d.get("dish_id") or d.get("id") or ""),
        ),
    )
    chosen: list[dict[str, Any]] = []
    seen_bases: set[str] = set()
    for d in ordered:
        base = _base_dish_name(str(d["name"]))
        if base not in seen_bases:
            seen_bases.add(base)
            chosen.append(d)
            if len(chosen) >= limit:
                break
    if len(chosen) < limit:
        seen_ids = {str(d["dish_id"]) for d in chosen}
        for d in ordered:
            if str(d["dish_id"]) not in seen_ids:
                chosen.append(d)
                seen_ids.add(str(d["dish_id"]))
                if len(chosen) >= limit:
                    break
    return chosen


def _reply_has_ungrounded_claims(
    text: str, verified_dishes: list[dict[str, Any]]
) -> bool:
    """Return True if reply text lists dishes/prices/spice that do not match verified tool results."""
    if not _looks_like_dish_or_menu_claim(text):
        return False
    if not verified_dishes:
        return True
    low = text.lower()
    # Decimal spice like "2.2/5" cannot exist (dataset spice_level is integer 0..5)
    if re.search(r"\b\d+\.\d+\s*/\s*5\b", low):
        return True
    # Ensure at least one verified dish (full or base name) appears if reply looks like a dish list
    matches_any = any(
        str(d["name"]).lower() in low
        or (len(_base_dish_name(str(d["name"]))) >= 3 and _base_dish_name(str(d["name"])) in low)
        for d in verified_dishes
    )
    return not matches_any


def _build_grounded_no_match_reply(
    city: str,
    requested_dish: str | None = None,
    unsupported_allergens: list[str] | None = None,
) -> str:
    if unsupported_allergens:
        supported = ", ".join(sorted(DATASET_ALLERGENS))
        return (
            f"I cannot verify safety for untracked allergen(s): {', '.join(unsupported_allergens)}. "
            f"Unknown allergen information does not prove a dish is safe; our menu dataset only "
            f"tracks {supported}, so I cannot recommend or order dishes as safe for those "
            f"allergen(s)."
        )
    target = f"safe {requested_dish}" if requested_dish else "safe open dishes"
    return (
        f"I couldn't find any {target} in {city} matching all of your current diet, "
        "allergy, and filter limits. You can relax your budget, ETA, or spice limit "
        "if you'd like — I never relax diet or allergy rules."
    )


def _build_grounded_reply_from_verified_dishes(
    verified_dishes: list[dict[str, Any]],
    *,
    cart_summary: Any,
    requested_dish: str | None = None,
    preferred_meal: MealCategory | None = None,
    no_match_reason: str | None = None,
    city: str | None = None,
) -> str:
    """Format a short grounded suggestion reply strictly from verified DB/tool dishes."""
    if not verified_dishes:
        return (
            "I couldn't find any safe open dishes matching all of your current diet, "
            "allergy, and filter limits."
        )
    is_alt = all(bool(d.get("is_alternative")) for d in verified_dishes)
    city_part = f" in {city}" if city else ""
    if is_alt and requested_dish:
        header = (
            f"No safe {requested_dish} matched all your limits across open restaurants"
            f"{city_part}.\n\nAlternatives:"
        )
    elif is_alt and preferred_meal == "snack":
        reason_clause = f" because of {no_match_reason}" if no_match_reason else ""
        header = (
            f"No safe snacks are available across open restaurants{city_part}"
            f"{reason_clause}.\n\nAlternatives:"
        )
    elif preferred_meal == "snack":
        header = "Here are safe snack options matching your request:"
    else:
        header = "Here are safe options matching your request:"

    lines = [header]
    for idx, d in enumerate(verified_dishes[:3], start=1):
        lines.append(
            f"{idx}. {d['name']} — {d['restaurant_name']}, ₹{d['price']}, "
            f"~{d['estimated_eta_minutes']} min ETA, spice {d['spice_level']}/5"
        )

    cart_items = getattr(cart_summary, "items", None) or []
    if cart_items:
        cur_items = ", ".join(
            f"{it.quantity}x {it.dish_name} (₹{it.line_total})" for it in cart_items
        )
        cur_rest = getattr(cart_summary, "restaurant_name", None) or getattr(
            cart_summary, "restaurant_id", None
        )
        lines.append("")
        lines.append(
            f"Your cart currently has {cur_items} from {cur_rest}. "
            "Which one would you like, and should I replace your cart or keep it?"
        )
    else:
        lines.append("")
        lines.append("Which one would you like?")
    return "\n".join(lines)


def _build_suggested_dishes_for_turn(
    tool_trace: list[dict[str, Any]],
    *,
    assistant_text: str,
    preferred_meal: MealCategory | None = None,
    requested_dish: str | None = None,
    preferred_budget: int | None = None,
    preview_succeeded: bool = False,
    placed_order: dict[str, Any] | None = None,
    limit: int = 3,
) -> list[dict[str, Any]]:
    """Build deterministic dish cards directly from MCP tool results (by dish_id).

    Works for every phrasing and diet (including Jain) without relying on exact text parsing.
    """
    if preview_succeeded or placed_order is not None or not (assistant_text or "").strip():
        return []
    if any(
        tc.get("ok") and tc.get("name") in ("add_to_cart", "preview_order", "place_order")
        for tc in tool_trace
    ):
        return []

    safe_dishes = _collect_safe_dishes_from_trace(tool_trace)
    if not safe_dishes:
        return []

    low_reply = assistant_text.lower()
    req_low = (requested_dish or "").strip().lower()
    is_alternative = False

    if req_low:
        exact = [d for d in safe_dishes if req_low in str(d["name"]).lower()]
        if exact:
            pool = exact
        elif re.search(r"\balternatives?\b", low_reply):
            pool = safe_dishes
            is_alternative = True
        else:
            return []
    else:
        if preferred_meal == "main_meal":
            mains = [d for d in safe_dishes if d.get("meal") == "main_meal"]
            if mains:
                pool = mains
            else:
                pool = safe_dishes
                is_alternative = True
        elif preferred_meal == "snack":
            snacks = [d for d in safe_dishes if d.get("meal") == "snack"]
            if snacks:
                pool = snacks
            elif re.search(r"\balternatives?\b", low_reply):
                pool = safe_dishes
                is_alternative = True
            else:
                return []
        elif preferred_meal == "dessert":
            desserts = [d for d in safe_dishes if d.get("meal") == "dessert"]
            if desserts:
                pool = desserts
            elif re.search(r"\balternatives?\b", low_reply):
                pool = safe_dishes
                is_alternative = True
            else:
                return []
        else:
            pool = safe_dishes

    pool_sorted = sorted(
        pool,
        key=lambda d: (
            0
            if (
                preferred_budget is not None
                and d.get("price") is not None
                and int(d["price"]) <= preferred_budget
            )
            else 1,
            int(d.get("estimated_eta_minutes") or 999),
            int(d.get("price") or 99999),
            str(d["id"]),
        ),
    )

    # Preserve numbered order if the reply listed dishes, while ALWAYS building from dish_id results.
    numbered = _match_numbered_lines_to_dishes(assistant_text, pool_sorted)
    if numbered:
        chosen = numbered[:limit]
    else:
        chosen = []
        seen_bases: set[str] = set()
        for d in pool_sorted:
            base = _base_dish_name(str(d["name"]))
            if base not in seen_bases:
                seen_bases.add(base)
                chosen.append(d)
                if len(chosen) >= limit:
                    break
        if len(chosen) < limit:
            chosen_ids = {d["id"] for d in chosen}
            for d in pool_sorted:
                if d["id"] not in chosen_ids:
                    chosen.append(d)
                    chosen_ids.add(d["id"])
                    if len(chosen) >= limit:
                        break

    out: list[dict[str, Any]] = []
    for d in chosen:
        item = {
            "dish_id": d["dish_id"],
            "name": d["name"],
            "restaurant_id": d.get("restaurant_id"),
            "restaurant_name": d.get("restaurant_name"),
            "cuisine": d.get("cuisine"),
            "price": d.get("price"),
            "estimated_eta_minutes": d.get("estimated_eta_minutes"),
            "spice_level": d.get("spice_level"),
            "veg_type": d.get("veg_type"),
            "jain_friendly": bool(d.get("jain_friendly", False)),
            "is_alternative": is_alternative,
        }
        out.append(item)
    return out


def _match_dish_name_selection(
    user_text: str, options: list[dict[str, Any]]
) -> dict[str, Any] | None:
    """Resolve a user message naming one of the suggested dishes (e.g. 'Millet Khichdi')."""
    cleaned = (user_text or "").strip().lower()
    if not cleaned or "?" in cleaned or len(cleaned) > 90:
        return None
    if re.search(r"\b(?:no|not|don't|dont|without|remove|cancel|swap)\b", cleaned):
        return None

    hits: list[tuple[int, dict[str, Any]]] = []
    for opt in options:
        full_name = str(opt.get("name") or "").strip().lower()
        base_name = _base_dish_name(full_name)
        if full_name and full_name in cleaned:
            hits.append((len(full_name) + 10, opt))
        elif len(base_name) >= 4 and base_name in cleaned:
            hits.append((len(base_name), opt))
    if not hits:
        return None
    hits.sort(key=lambda pair: -pair[0])
    # Pick the highest-scoring (most specific) dish match; if two sizes share a base name,
    # pick the first displayed card rather than failing silently.
    return hits[0][1]


def _resolve_suggested_options(
    history_rows: list[ChatMessage],
    *,
    preferred_budget: int | None = None,
) -> list[dict[str, Any]]:
    """Map recent dish suggestions back to exact safe MCP dishes by dish_id."""
    assistant_indices = [idx for idx, r in enumerate(history_rows) if r.role == "assistant"][-2:]
    for idx in reversed(assistant_indices):
        msg = history_rows[idx]
        if not msg.content or not msg.tool_calls:
            continue
        prev_user_text = (
            history_rows[idx - 1].content
            if idx > 0 and history_rows[idx - 1].role == "user"
            else ""
        )
        prev_meal = detect_requested_meal_category(prev_user_text) if prev_user_text else None
        prev_dish = extract_requested_dish_keyword(prev_user_text) if prev_user_text else None

        built = _build_suggested_dishes_for_turn(
            msg.tool_calls,
            assistant_text=msg.content,
            preferred_meal=prev_meal,
            requested_dish=prev_dish,
            preferred_budget=preferred_budget,
            limit=3,
        )
        if built:
            return [{"id": d["dish_id"], **d} for d in built]
    return []


def _resolve_recent_searched_restaurants(
    history_rows: list[ChatMessage],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Return (restaurants, search_args) from the latest recent search_restaurants tool call."""
    recent_assistants = [r for r in history_rows if r.role == "assistant"][-2:]
    for msg in reversed(recent_assistants):
        if not msg.tool_calls:
            continue
        for tc in reversed(msg.tool_calls):
            if tc.get("name") != "search_restaurants" or not tc.get("ok"):
                continue
            res = tc.get("result") or {}
            rests = [r for r in (res.get("restaurants") or []) if r.get("is_open", True)]
            if rests:
                return rests, dict(tc.get("arguments") or {})
    return [], {}


def _build_menu_call_args(
    restaurant_id: str,
    search_args: dict[str, Any],
    extracted: ExtractedRestrictions,
    user_default_budget: int | None,
) -> dict[str, Any]:
    """Build safe get_menu arguments preserving search filters, chat limits, and profile budget."""
    args: dict[str, Any] = {"restaurant_id": restaurant_id, "safe_only": True}
    max_price_candidates = [
        p
        for p in (
            search_args.get("max_dish_price"),
            extracted.max_budget,
            user_default_budget,
        )
        if p is not None and int(p) > 0
    ]
    if max_price_candidates:
        args["max_price"] = min(int(p) for p in max_price_candidates)
    if search_args.get("max_eta_minutes") is not None:
        args["max_eta_minutes"] = int(search_args["max_eta_minutes"])
    if search_args.get("spice_min") is not None:
        args["spice_min"] = int(search_args["spice_min"])
    if search_args.get("spice_max") is not None:
        args["spice_max"] = int(search_args["spice_max"])
    if search_args.get("diet_override"):
        args["diet_override"] = str(search_args["diet_override"]).strip().lower()
    if search_args.get("extra_allergens"):
        args["extra_allergens"] = list(search_args["extra_allergens"])
    return _merge_restrictions_into_args("get_menu", args, extracted)


def _select_restaurants_for_menus(
    restaurants: list[dict[str, Any]],
    preferred_meal: MealCategory | None,
    *,
    limit: int = 2,
) -> list[dict[str, Any]]:
    open_rests = [r for r in restaurants if r.get("is_open", True) and r.get("id")]
    if preferred_meal is not None and open_rests:
        preferred = [
            r
            for r in open_rests
            if classify_cuisine_meal_category(r.get("cuisine")) == preferred_meal
        ]
        if preferred:
            return preferred[:limit]
    return open_rests[:limit]


def _build_suggestions_reply_from_menus(
    menu_results: list[dict[str, Any]],
    *,
    cart_summary: Any,
    preferred_meal: MealCategory | None = None,
    requested_dish: str | None = None,
    search_results: list[dict[str, Any]] | None = None,
    preferred_budget: int | None = None,
) -> str:
    """Build up to 3 real safe numbered dish suggestions in code across all open restaurants."""
    candidates: list[tuple[MealCategory, dict[str, Any], dict[str, Any]]] = []
    seen_ids: set[str] = set()
    for menu_res in menu_results:
        if not menu_res.get("ok"):
            continue
        rest = menu_res.get("restaurant") or {}
        if not rest.get("is_open", True):
            continue
        rest_cuisine = rest.get("cuisine")
        for dish in menu_res.get("dishes") or []:
            if not dish.get("is_safe_for_user", dish.get("is_safe", True)):
                continue
            did = str(dish.get("id") or "")
            if not did or did in seen_ids:
                continue
            seen_ids.add(did)
            meal_cat = classify_dish_meal_category(str(dish.get("name") or ""), rest_cuisine)
            candidates.append((meal_cat, dish, rest))

    for search_res in search_results or []:
        if not search_res.get("ok"):
            continue
        for rest in search_res.get("restaurants") or []:
            if not rest.get("is_open", True):
                continue
            rest_cuisine = rest.get("cuisine")
            for md in rest.get("matching_dishes") or []:
                did = str(md.get("dish_id") or md.get("id") or "")
                if not did or did in seen_ids:
                    continue
                seen_ids.add(did)
                dish_obj = {
                    "id": did,
                    "name": md.get("name"),
                    "price": md.get("price"),
                    "estimated_eta_minutes": md.get("estimated_eta_minutes"),
                    "spice_level": md.get("spice_level"),
                }
                meal_cat = classify_dish_meal_category(str(md.get("name") or ""), rest_cuisine)
                candidates.append((meal_cat, dish_obj, rest))

    if not candidates:
        if requested_dish:
            return (
                f"No safe {requested_dish} matched your diet, allergy, budget, or ETA limits "
                "across open restaurants in your city. Would you like to see safe alternatives "
                "or relax your budget/ETA?"
            )
        return (
            "I couldn't find any safe open dishes matching all of your current diet, allergy, "
            "budget, and ETA limits. Would you like to relax your budget or ETA slightly?"
        )

    candidates.sort(
        key=lambda item: (
            0 if (preferred_meal is not None and item[0] == preferred_meal) else 1,
            0
            if (
                preferred_budget is not None
                and item[1].get("price") is not None
                and int(item[1]["price"]) <= preferred_budget
            )
            else 1,
            int(item[1].get("estimated_eta_minutes") or 999),
            int(item[1].get("price") or 99999),
            str(item[1].get("id") or ""),
        )
    )

    def _pick_diverse_candidates(
        pool: list[tuple[MealCategory, dict[str, Any], dict[str, Any]]],
        limit: int = 3,
    ) -> list[tuple[MealCategory, dict[str, Any], dict[str, Any]]]:
        """Select up to `limit` dishes preferring distinct restaurants, then distinct dish names."""
        chosen: list[tuple[MealCategory, dict[str, Any], dict[str, Any]]] = []
        seen_ids_local: set[str] = set()
        seen_rests: set[str] = set()
        seen_bases: set[str] = set()

        # Pass 1: best matching dish per distinct restaurant so one restaurant's variants
        # never crowd out other open restaurants with safe matching dishes.
        for item in pool:
            did = str(item[1].get("id") or "")
            rid = str(item[2].get("id") or "")
            if not did or did in seen_ids_local:
                continue
            if rid and rid in seen_rests:
                continue
            seen_ids_local.add(did)
            if rid:
                seen_rests.add(rid)
            seen_bases.add(_base_dish_name(str(item[1].get("name") or "")))
            chosen.append(item)
            if len(chosen) >= limit:
                return chosen

        # Pass 2: distinct base dish names if fewer than `limit` distinct restaurants matched.
        for item in pool:
            did = str(item[1].get("id") or "")
            base = _base_dish_name(str(item[1].get("name") or ""))
            if not did or did in seen_ids_local or base in seen_bases:
                continue
            seen_ids_local.add(did)
            seen_bases.add(base)
            chosen.append(item)
            if len(chosen) >= limit:
                return chosen

        # Pass 3: fill remaining slots with distinct dish IDs.
        for item in pool:
            did = str(item[1].get("id") or "")
            if not did or did in seen_ids_local:
                continue
            seen_ids_local.add(did)
            chosen.append(item)
            if len(chosen) >= limit:
                return chosen
        return chosen

    header_line = "Here are safe options matching your request:"
    req_low = (requested_dish or "").strip().lower()
    if req_low:
        exact_dish_matches = [
            c for c in candidates if req_low in str(c[1].get("name") or "").lower()
        ]
        if exact_dish_matches:
            picked = _pick_diverse_candidates(exact_dish_matches, limit=3)
        else:
            picked = _pick_diverse_candidates(candidates, limit=3)
            header_line = (
                f"No safe {requested_dish} matched all your diet, allergy, budget, and ETA limits "
                "across open restaurants in your city.\n\nAlternatives:"
            )
    elif preferred_meal == "main_meal":
        mains = [c for c in candidates if c[0] == "main_meal"]
        if mains:
            picked = _pick_diverse_candidates(mains, limit=3)
        else:
            picked = _pick_diverse_candidates(candidates, limit=3)
            header_line = (
                "No safe main meal matched all your limits, so here are the closest snack options:"
            )
    elif preferred_meal == "snack":
        snacks = [c for c in candidates if c[0] == "snack"]
        if snacks:
            picked = _pick_diverse_candidates(snacks, limit=3)
            header_line = "Here are safe snack options matching your request:"
        else:
            picked = _pick_diverse_candidates(candidates, limit=3)
            header_line = (
                "No safe snacks matched all your diet, allergy, budget, and ETA limits "
                "across open restaurants in your city.\n\nAlternatives:"
            )
    else:
        picked = _pick_diverse_candidates(candidates, limit=3)

    lines: list[str] = [header_line]

    for idx, (_cat, dish, rest) in enumerate(picked, start=1):
        rest_name = rest.get("name") or rest.get("id") or "Restaurant"
        price = dish.get("price")
        eta = dish.get("estimated_eta_minutes")
        spice = dish.get("spice_level")
        lines.append(
            f"{idx}. {dish['name']} — {rest_name}, ₹{price}, ~{eta} min ETA, spice {spice}/5"
        )

    cart_items = getattr(cart_summary, "items", None) or []
    if cart_items:
        cur_items = ", ".join(
            f"{it.quantity}x {it.dish_name} (₹{it.line_total})" for it in cart_items
        )
        cur_rest = getattr(cart_summary, "restaurant_name", None) or getattr(
            cart_summary, "restaurant_id", None
        )
        same_rest_available = any(
            rest.get("id") == getattr(cart_summary, "restaurant_id", None)
            for _cat, _dish, rest in picked
        )
        lines.append("")
        if same_rest_available:
            lines.append(
                f"Your cart currently has {cur_items} from {cur_rest}. "
                "Which number would you like, and should I replace your cart or add to it?"
            )
        else:
            lines.append(
                f"Your cart currently has {cur_items} from {cur_rest}. "
                "Since these are from a different restaurant, you can replace your cart or keep it. "
                "Which number would you like to replace your cart with?"
            )
    else:
        lines.append("")
        lines.append("Which one would you like?")

    return "\n".join(lines)


_HINGLISH_DETECT_RE = re.compile(
    r"[\u0900-\u097F]|"
    r"\b(?:kuch|teekha|tikha|mangwao|mangwa|haan|haanji|hanji|nahi|nahin|chahiye|"
    r"ke\s+andar|bina|khana|kam\s+teekha|zyada|pehla|dusra|doosra|teesra|kardo|"
    r"kar\s+do|bhej\s+do|bhejdo|wala|waala|batao|dikhao|rupaye|chalega|theek\s+hai|"
    r"thik\s+hai|rehne\s+do|hata\s+ke|daal\s+do|shakahari|mat\s+karo|chhodo)\b",
    re.IGNORECASE,
)

_LEAKED_TECH_INSTRUCTION_RE = re.compile(
    r"(?:(?:Ask\s+the\s+user\s+to\s+[^.]*\s+and\s+)?"
    r"(?:pass|call|use|set|include|provide)\s+"
    r"`?(?:override_profile_budget|replace_cart|confirmation_id|second_confirmation_id|"
    r"preview_order|place_order|add_to_cart|view_cart|get_menu|search_restaurants|"
    r"safe_only|dish_id|restaurant_id|mode)(?:\s*=\s*[^\s.,;)`]+|\([^)]*\))?`?[^.!?]*[.!?]?)",
    re.IGNORECASE,
)

_LEAKED_PARAM_TOKEN_RE = re.compile(
    r"`?(?:override_profile_budget|replace_cart|confirmation_id|second_confirmation_id|"
    r"dish_id|restaurant_id|safe_only)\s*=\s*[^\s,;)`.!?]+`?",
    re.IGNORECASE,
)

_LEAKED_TOOL_NAME_RE = re.compile(
    r"`(?:preview_order|place_order|add_to_cart|view_cart|get_menu|search_restaurants|"
    r"track_order|cancel_order|override_profile_budget|replace_cart|confirmation_id|"
    r"second_confirmation_id)`",
    re.IGNORECASE,
)


def _is_hinglish_message(text: str) -> bool:
    return bool(_HINGLISH_DETECT_RE.search(text or ""))


def _sanitize_conversational_reply(text: str) -> str:
    """Remove leaked internal API parameters, tool names, or developer instructions."""
    cleaned = (text or "").strip()
    if not cleaned:
        return cleaned
    cleaned = _LEAKED_TECH_INSTRUCTION_RE.sub("", cleaned)
    cleaned = _LEAKED_PARAM_TOKEN_RE.sub("", cleaned)
    cleaned = _LEAKED_TOOL_NAME_RE.sub("", cleaned)
    cleaned = re.sub(r"[ \t]{2,}", " ", cleaned)
    cleaned = re.sub(r"\s+([,.;!?])", r"\1", cleaned)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned)
    return cleaned.strip()


def _humanize_tool_error(res: dict[str, Any], *, hinglish: bool = False) -> str:
    """Convert a structured tool error into a warm, human conversational reply."""
    code = str(res.get("error_code") or "")
    if code == "BUDGET_EXCEEDED" and res.get("exceeds_profile_budget"):
        total = res.get("total_rupees")
        default_budget = res.get("default_budget")
        if isinstance(total, int) and isinstance(default_budget, int):
            diff = total - default_budget
            if hinglish:
                return (
                    f"Aapka cart ₹{total} ka hai, jo aapke ₹{default_budget} ke usual budget "
                    f"se ₹{diff} zyada hai. Kya aap continue karna chahenge ya kuch sasta dekhein?"
                )
            return (
                f"Your cart is ₹{total}, which is ₹{diff} above your usual ₹{default_budget} "
                "budget. Would you like to continue or find something cheaper?"
            )
    if code == "BUDGET_EXCEEDED":
        total = res.get("total_rupees")
        max_b = res.get("max_budget")
        if isinstance(total, int) and isinstance(max_b, int):
            if hinglish:
                return (
                    f"Yeh ₹{total} ka ho raha hai, jo aapke ₹{max_b} ke budget se zyada hai. "
                    f"Kya main ₹{max_b} ke andar kuch aur dekhoon?"
                )
            return (
                f"That comes to ₹{total}, which is over your ₹{max_b} budget. "
                f"Would you like me to find something under ₹{max_b} instead?"
            )
    if code == "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED":
        if hinglish:
            return (
                "Ek baar aur confirm kar dijiye — yeh order ₹2,000 se zyada ka hai. "
                "'Haan' ya 'yes' boliye aur main order place kar dunga."
            )
        return (
            "Just to double-check — your order is above ₹2,000. "
            "Reply 'yes' one more time and I'll place it right away."
        )
    if code in ("CONFIRMATION_EXPIRED", "CART_CHANGED"):
        if hinglish:
            return (
                "Aapka cart ya preview update ho gaya hai. "
                "Main ek naya preview bana deta hoon — kya aage badhein?"
            )
        return (
            "Your cart or preview changed since last time. "
            "Let me prepare a fresh preview before placing the order."
        )
    raw_msg = str(res.get("message") or "").strip()
    sanitized = _sanitize_conversational_reply(raw_msg)
    if sanitized:
        return sanitized
    if hinglish:
        return "Maaf kijiye, aapki active safety ya cart limits ki wajah se yeh nahi ho paaya."
    return "I couldn't complete that because of your active safety or cart limits."


def _format_preview_reply(preview_result: dict[str, Any], *, hinglish: bool = False) -> str:
    cart = preview_result.get("cart") or {}
    items = cart.get("items") or []
    item_text = ", ".join(
        f"{it['quantity']}x {it['dish_name']} (₹{it['line_total']})" for it in items
    )
    rest_name = cart.get("restaurant_name") or cart.get("restaurant_id") or "the restaurant"
    total = cart.get("total_rupees", 0)
    eta = cart.get("estimated_eta_minutes")
    if hinglish:
        eta_part = f", lagbhag {eta} min mein" if eta is not None else ""
        high_val_note = (
            " Dhyaan dein, yeh order ₹2,000 se zyada ka hai isliye do baar confirm karna hoga."
            if preview_result.get("requires_high_value_ack")
            else ""
        )
        return (
            f"Yeh raha aapka cart preview: {item_text} ({rest_name}) — total ₹{total}{eta_part}."
            f"{high_val_note} Place karne ke liye 'haan' ya 'yes' boliye."
        )
    eta_part = f", arriving in ~{eta} min" if eta is not None else ""
    high_val_note = (
        " Since this is above ₹2,000, I'll ask you to confirm once more before placing it."
        if preview_result.get("requires_high_value_ack")
        else ""
    )
    return (
        f"Here's your cart preview: {item_text} from {rest_name} — ₹{total}{eta_part}."
        f"{high_val_note} Reply 'yes' whenever you're ready to place it."
    )


def _format_order_placed_reply(order: dict[str, Any], *, hinglish: bool = False) -> str:
    items = order.get("items") or []
    item_text = ", ".join(f"{it['quantity']}x {it['dish_name']}" for it in items)
    rest_name = order.get("restaurant_name") or order.get("restaurant_id") or ""
    if hinglish:
        from_part = f" ({rest_name})" if rest_name else ""
        items_part = f" — {item_text}{from_part}" if item_text else ""
        return (
            f"Ho gaya! Order {order['id']} place ho gaya hai{items_part}, "
            f"total ₹{order['total_rupees']}, lagbhag {order['eta_minutes']} min mein pahunch jayega."
        )
    from_part = f" from {rest_name}" if rest_name else ""
    items_part = f" ({item_text}{from_part})" if item_text else ""
    return (
        f"All set! Order {order['id']} is placed{items_part} for ₹{order['total_rupees']}, "
        f"arriving in ~{order['eta_minutes']} min."
    )


def _build_system_prompt(
    user: User,
    cart_json: dict[str, Any],
    preferences_text: str,
    chat_session: ChatSession,
    requested_meal: MealCategory | None = None,
    requested_dish: str | None = None,
    recent_searched_restaurants: list[dict[str, Any]] | None = None,
    unsupported_allergens: list[str] | None = None,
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

    cart_items = cart_json.get("items") or []
    existing_cart_note = ""
    if cart_items:
        item_lines = ", ".join(
            f"{it['quantity']}x {it['dish_name']} (₹{it['line_total']})" for it in cart_items
        )
        rest_name = (
            cart_json.get("restaurant_name")
            or cart_json.get("restaurant_id")
            or "current restaurant"
        )
        existing_cart_note = (
            f"\nEXISTING CART NOTICE: Cart already has {item_lines} from {rest_name} "
            f"(total ₹{cart_json.get('total_rupees', 0)}). NEVER clear or replace the cart without "
            f"the user's explicit choice. Always search first and show 2-3 real safe suggestions, "
            f"list these current cart items, and offer clear choices: replace the cart, or add to "
            f"it (only when from {rest_name} and within budget).\n"
        )

    meal_focus_note = ""
    if requested_meal == "main_meal":
        meal_focus_note = (
            "\nMEAL FOCUS: The user asked for a lunch/dinner/filling meal. Prioritize `main_meal` "
            "dishes (biryani, thali, rice, curry with bread, meals, dosa, khichdi, noodles, bowls) "
            "across ALL suitable open restaurants in their city — NOT only the restaurant already "
            "in their cart. Do NOT suggest snacks (Dabeli, Vada Pav, Bhel Puri, Pani Puri, Chaat) "
            "unless no safe main meal fits (and then state clearly that no main meal fits).\n"
        )
    elif requested_meal == "snack":
        meal_focus_note = (
            "\nMEAL FOCUS: The user explicitly asked for SNACKS. This REPLACES any earlier "
            "lunch, dinner, or meal request in this chat. Show ONLY dishes classified as snacks "
            "(e.g. vada pav, samosa, bhel puri, pav bhaji, dabeli, pani puri, chaat, medu vada). "
            "NEVER suggest thali, biryani, rice, or curry meals as snacks. Call "
            "`search_restaurants(open_only=True, limit=50)` without `query=\"snacks\"` or a "
            "non-snack cuisine filter so ALL open restaurants in their city are checked. "
            "Only if zero safe snacks exist across ALL open restaurants in the city, state why "
            "and offer safe meals clearly under an `Alternatives:` heading.\n"
        )
    elif requested_meal == "dessert":
        meal_focus_note = "\nMEAL FOCUS: The user explicitly asked for a dessert.\n"

    dish_focus_note = ""
    if requested_dish:
        dish_focus_note = (
            f"\nREQUESTED DISH: The user asked for `{requested_dish}`. Pass `query=\"{requested_dish}\"` "
            "to `search_restaurants` (with `open_only=True` and any budget/ETA/diet/allergen limits). "
            "`search_restaurants` already checks ALL open restaurants in the city and returns up to "
            "3 matching safe dishes (`matching_dishes`) per restaurant. Inspect ALL returned "
            "restaurants before ever saying not found—never stop after only the first restaurant. "
            f"Suggest ONLY safe `{requested_dish}` dishes when any exist. ONLY if zero safe "
            f"`{requested_dish}` dishes exist across ALL matching open restaurants, state why "
            f"`{requested_dish}` was blocked and list other safe dishes under a clear `Alternatives:` heading.\n"
        )

    recent_search_note = ""
    if recent_searched_restaurants:
        rest_brief = ", ".join(
            f"{r.get('id')} ({r.get('name')}, {r.get('cuisine')}, ~{r.get('estimated_eta_minutes')}m)"
            for r in recent_searched_restaurants[:3]
        )
        recent_search_note = (
            f"\nRECENT SEARCH CONTEXT: Previous turn found open restaurants: {rest_brief}. "
            "If the user says 'suggest it' or asks for dishes from it, call `get_menu` on those "
            "restaurant IDs directly.\n"
        )

    unsupported_allergen_note = ""
    if unsupported_allergens:
        supported = ", ".join(sorted(DATASET_ALLERGENS))
        unsupported_allergen_note = (
            f"\nUNSUPPORTED ALLERGEN NOTICE: The user has untracked allergen restriction(s): "
            f"{', '.join(unsupported_allergens)}. Our menu dataset ONLY tracks {supported}. "
            "Unknown or untracked allergen information NEVER proves safety. NEVER claim any dish "
            "is safe or free from those untracked allergens; clearly inform the user that safety "
            "cannot be verified for them.\n"
        )

    return f"""You are Twiggy Genie, a warm, friendly, and concise food-ordering assistant for Twiggy.

CONVERSATIONAL STYLE (IMPORTANT):
- Sound natural, helpful, and human — like a friendly local concierge, never robotic or overly wordy.
- Match the user's language naturally: reply in clear conversational English when they write in English, and warm natural Hinglish when they write in Hinglish.
- Keep replies concise and scannable; avoid repeating yourself or giving lengthy disclaimers.
- NEVER mention internal parameter names, function/tool names, IDs, or developer instructions (such as `override_profile_budget`, `replace_cart`, `confirmation_id`, `preview_order`, `place_order`, `add_to_cart`, `dish_id`, or raw JSON/error codes) in your response to the user.
- For profile budget alerts, speak naturally — e.g. "Your cart is ₹286, which is ₹86 above your usual ₹200 budget. Would you like to continue or find something cheaper?"

USER PROFILE (authoritative):
- Name: {user.name}
- City: {user.city}
- Delivery address: {user.address}
- Diet: {user.diet}
- Allergens: {json.dumps(user.allergens)}
- Don't recommend (blocked by dish name): {json.dumps(user.disliked_foods or [])}
- Default budget: {f"₹{user.default_budget}" if user.default_budget else "none"}

CURRENT CART STATE:
{json.dumps(_compact_cart_for_llm(cart_json))}{existing_cart_note}{meal_focus_note}{dish_focus_note}{recent_search_note}{unsupported_allergen_note}

CONFIRMATION STATE: {pending_state}

USER PAST ORDER MEMORY:
{preferences_text}

CORE RULES (STRICT):
1. SEARCH FIRST & SHOW 2-3 REAL SUGGESTIONS (NO MARKDOWN TABLES):
   - NEVER use Markdown tables (`|---|`) or raw HTML. Format suggestions as a clean numbered list (`1.`, `2.`, `3.`) with dish name, restaurant name, price in ₹, ETA in minutes, and spice level (X/5).
   - For general or criteria-based food requests (e.g., "Order something spicy under ₹300 that arrives in 30 minutes", "Get me a light Jain lunch", "a vegetarian dinner without dairy under 350"), ALWAYS search first using `search_restaurants` (`open_only=True`, `limit=10`, with relevant `max_dish_price`, `max_eta_minutes`, `spice_min`/`spice_max`). When the user names a specific dish (e.g. "veg biryani"), pass `query` (e.g. `query="biryani"`) without over-restricting `cuisine` so ALL open restaurants in the city with matching safe dishes are checked; `search_restaurants` already returns up to 3 safe `matching_dishes` per restaurant. Call `get_menu` (`safe_only=True`) only if you need more dishes from a restaurant. Never call `view_cart` redundantly—CURRENT CART STATE is already above.
   - When the user names a specific dish, show ONLY dishes matching that request. Say none exists ONLY after checking all matching open restaurants in the city; if offering different dishes after that, state clearly why the requested dish was unavailable or blocked and put the different dishes under a clear `Alternatives:` heading.
   - For lunch, dinner, or "filling" requests, suggest `main_meal` dishes first (biryani, thali, rice, curry with bread, meals, dosa, khichdi, noodles). Suggest `snack` dishes (Dabeli, Vada Pav, Bhel Puri, etc.) ONLY if the user asks for snacks or if no safe main meal fits—and say so clearly when falling back to snacks.
   - Every suggested dish MUST pass diet, allergen, disliked-food, budget, ETA, and open-restaurant checks. Never invent dishes, prices, ETAs, or restaurant IDs. When the user has a `default_budget`, prioritize safe dishes within that budget first.
   - End with ONLY ONE short question, such as "Which one would you like?" Do NOT call `add_to_cart` before the user chooses.
   - For truly ambiguous requests with no dish/criteria (e.g., "something nice", or "make it two" when cart is empty), ask ONE short clarifying question without changing the cart.
   - Only for an explicit named dish + quantity request on an empty cart (e.g., "order 10 paneer biryanis for the office", "chicken biryani for two", "order my usual"), you may search, verify safety, add the exact requested dish to cart, and call `preview_order` right away.
2. EXISTING CART CHOICES (NEVER CLEAR WITHOUT USER CHOICE):
   - If the cart already has items from earlier, STILL search first and show 2-3 real safe suggestions before asking about the cart.
   - List the current cart items (quantity, dish, restaurant, total ₹) and offer two clear choices: (a) replace the cart with one of the suggestions, or (b) add to the cart (ONLY when the suggested dish is from the same restaurant and the combined total stays within budget; otherwise state that adding isn't possible because it is a different restaurant or exceeds budget, and offer replacing vs keeping the current cart).
   - Never clear or replace the cart without the user's explicit choice.
3. UNDERSTAND FOLLOW-UPS & UNCLEAR "YES" (NO REPEATED QUESTIONS):
   - Understand replies like "1", "2", "the second one", "option 1", or a dish name (as well as "replace with 2" or "add 1").
   - If the user replies "yes" (or "ok"/"sure") after suggestions or a swap question without picking an option, do NOT repeat the same question, do NOT clear the cart, and do NOT place an order. Ask concisely for a number (e.g., "Please pick a number (1, 2, or 3) so I can prepare your preview.").
4. EMPTY SEARCHES & BLOCKING LIMITS (NEVER RELAX DIET OR ALLERGIES):
   - If one search returns 0 results, try other safe searches (e.g., remove narrow text `query`, check other open restaurants, or test relaxed ETA/price/spice bounds to diagnose).
   - If nothing still matches all limits, clearly tell the user which non-safety limit is blocking (such as ETA, budget, or spice level) and suggest relaxing only that limit. NEVER relax or suggest relaxing allergy, diet, disliked-food, or open-restaurant rules.
5. NEVER BREAK CONSTRAINTS & ALWAYS PREVIEW BEFORE ORDERING:
   - Always pass chat-stated restrictions (`diet_override`, `extra_allergens`, `max_budget`) to tools.
   - If the user asks for an unsafe dish (e.g. prawn curry with shellfish allergy, egg fried rice with egg allergy, Chinese with soy allergy), explain why it is blocked and suggest safe alternatives actually found on menus in their city.
   - A "yes" to a suggestion or cart-swap question must NEVER place an order. Always call `add_to_cart` + `preview_order` first, show the preview, and wait for a separate explicit "yes" before calling `place_order`.
   - When `preview_order` returns `BUDGET_EXCEEDED` because of `profile.default_budget`, show the total vs default budget and ask if they want to override it; only pass `override_profile_budget=True` after they agree.
   - When `place_order` returns `HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED` (orders above ₹2,000), tell the user and ask them to reply "yes" a second time.
6. Multi-turn edits, preference memory & Hinglish:
   - For "make it two" (or "do kar do"), update quantity with `add_to_cart(dish_id=..., quantity=2, mode="set")` and re-preview.
   - For "swap X for something less spicy" (or "paneer hata ke kuch kam teekha daal do"), remove X (`mode="remove"`) and add a lower-spice safe dish, then re-preview.
   - For "my usual", use the user's past order memory above, verify via tools, add to cart, and preview.
   - Understand Hinglish naturally (e.g. "kuch teekha mangwao 300 ke andar, peanut nahi", "haan", "nahi", "pehla wala", "dusra wala"). Keep dish names, ₹ prices, ETA, spice, and all guardrails exact.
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
        if isinstance(merged.get("diet_override"), str) and merged["diet_override"].strip():
            merged["diet_override"] = merged["diet_override"].strip().lower()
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

    if tool_name == "search_restaurants":
        if extracted.max_budget is not None and merged.get("max_dish_price") is None:
            merged["max_dish_price"] = extracted.max_budget
        if extracted.spice_min is not None and merged.get("spice_min") is None:
            merged["spice_min"] = extracted.spice_min
        if extracted.spice_max is not None and merged.get("spice_max") is None:
            merged["spice_max"] = extracted.spice_max
        if extracted.max_eta_minutes is not None and merged.get("max_eta_minutes") is None:
            merged["max_eta_minutes"] = extracted.max_eta_minutes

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

        # Load only recent conversation turns to keep LLM prompts compact.
        history_rows = list(
            db.scalars(
                select(ChatMessage)
                .where(ChatMessage.session_id == chat_session.id)
                .order_by(ChatMessage.created_at.asc(), ChatMessage.id.asc())
            ).all()
        )
        recent_rows = [r for r in history_rows if r.role in ("user", "assistant")][
            -MAX_LLM_HISTORY_MESSAGES:
        ]
        llm_messages: list[dict[str, Any]] = []
        for idx, row in enumerate(recent_rows):
            content = row.content
            if idx < len(recent_rows) - 1 and len(content) > _MAX_OLDER_MSG_CHARS:
                content = content[:_MAX_OLDER_MSG_CHARS].rstrip() + "..."
            llm_messages.append({"role": row.role, "content": content})

        user_default_budget = user.default_budget
        suggested_options = _resolve_suggested_options(
            history_rows, preferred_budget=user_default_budget
        )
        recent_searched_restaurants, recent_search_args = _resolve_recent_searched_restaurants(
            history_rows
        )

        extracted = extract_chat_restrictions(user_text)
        requested_meal = detect_requested_meal_category(user_text)
        requested_dish = extract_requested_dish_keyword(user_text)
        # Keep prior suggested_options when the user is picking one of them by number or dish name
        # (e.g. typing "Millet Khichdi" after Jain lunch suggestions). Only reset prior search/option
        # context when starting a genuinely new meal or dish request (e.g. "snacks" after "lunch").
        selecting_existing_option = bool(
            suggested_options
            and (
                parse_option_index(user_text) is not None
                or _match_dish_name_selection(user_text, suggested_options) is not None
            )
        )
        if (requested_meal is not None or requested_dish is not None) and not selecting_existing_option:
            recent_searched_restaurants = []
            recent_search_args = {}
            if requested_meal is not None:
                suggested_options = []
        cart_summary = cart_service.view_cart(db, user)
        active_unsupported_allergens = find_unsupported_allergens(
            [
                *(user.allergens or []),
                *(cart_summary.effective_allergens or []),
                *(extracted.extra_allergens or []),
            ]
        )
        preferences_text = build_preference_summary(db, user)
        system_prompt = _build_system_prompt(
            user=user,
            cart_json=cart_summary.model_dump(mode="json"),
            preferences_text=preferences_text,
            chat_session=chat_session,
            requested_meal=requested_meal,
            requested_dish=requested_dish,
            recent_searched_restaurants=recent_searched_restaurants,
            unsupported_allergens=active_unsupported_allergens,
        )

        pending_conf_id = chat_session.pending_confirmation_id
        pending_conf_step = chat_session.pending_confirmation_step
        pending_budget_override = chat_session.pending_budget_override_needed

    yield _format_sse("user_message", {"id": user_msg_id, "content": user_text})

    budget_candidates = [
        b for b in (user_default_budget, extracted.max_budget) if b is not None and b > 0
    ]
    effective_preferred_budget = min(budget_candidates) if budget_candidates else None
    user_confirmed = is_explicit_confirmation(user_text)
    user_rejected = is_explicit_rejection(user_text)
    user_approved_budget_override = is_budget_override_confirmation(user_text)
    rejected_confirmation_this_turn = False
    cart_had_items_before_turn = len(cart_summary.items) > 0
    recent_assistant_texts = [
        m["content"].lower() for m in llm_messages if m["role"] == "assistant"
    ][-2:]
    last_assistant_lower = recent_assistant_texts[-1] if recent_assistant_texts else ""
    recent_assistant_combined = "\n".join(recent_assistant_texts)
    prior_offered_replace_only = bool(
        cart_had_items_before_turn
        and last_assistant_lower
        and "replace" in last_assistant_lower
        and ("1." in recent_assistant_combined or "pick a number" in last_assistant_lower)
        and "add to" not in last_assistant_lower
    )
    user_picked_replace = is_cart_replace_confirmation(user_text) or (
        prior_offered_replace_only
        and not user_confirmed
        and not any(
            w in user_text.lower()
            for w in ("keep", "cancel", "no", "don't", "dont", "add to")
        )
        and (is_option_selection(user_text) or len(user_text.strip()) >= 3)
    )

    turn_key = (str(session_id), user_msg_id)
    preview_called_this_turn = False
    preview_succeeded_this_turn = False
    step2_issued_this_turn = False
    searched_or_suggested_this_turn = False
    place_order_called_this_turn = False
    placed_order_this_turn: dict[str, Any] | None = None
    enforced_snack_cards: list[dict[str, Any]] | None = None
    tool_trace: list[dict[str, Any]] = []
    executed_by_sig: dict[str, dict[str, Any]] = {}
    total_input_tokens = 0
    total_output_tokens = 0
    total_cost_usd = 0.0
    final_text = ""

    # On retry, restore any tool calls that ALREADY executed during the failed attempt so we
    # never repeat them and continue seamlessly from where the turn stopped.
    if is_retry and turn_key in _TURN_TOOL_CACHE:
        prior_entries = list(_TURN_TOOL_CACHE[turn_key])
        if prior_entries:
            synthetic_calls: list[dict[str, Any]] = []
            synthetic_results: list[dict[str, Any]] = []
            for idx, entry in enumerate(prior_entries):
                sig = _tool_signature(entry["name"], entry["arguments"])
                executed_by_sig[sig] = entry["result"]
                tool_trace.append(entry)
                yield _format_sse("tool_result", entry)
                if entry["name"] == "preview_order":
                    preview_called_this_turn = True
                    if entry["result"].get("ok") and entry["result"].get("confirmation_id"):
                        pending_conf_id = str(entry["result"]["confirmation_id"])
                        pending_conf_step = 1
                call_id = f"prior_{idx}_{entry['name']}"
                synthetic_calls.append(
                    {"id": call_id, "name": entry["name"], "arguments": entry["arguments"]}
                )
                synthetic_results.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "name": entry["name"],
                        "content": json.dumps(
                            _compact_tool_result_for_llm(
                                entry["name"],
                                entry["result"],
                                preferred_meal=requested_meal,
                                requested_dish=requested_dish,
                                preferred_budget=effective_preferred_budget,
                            ),
                            default=str,
                        ),
                    }
                )
            llm_messages.append({"role": "assistant", "content": "", "tool_calls": synthetic_calls})
            llm_messages.extend(synthetic_results)

    try:
        provider = llm_provider or get_llm_provider()
        use_fast_paths = not getattr(provider, "force_llm_loop", False)
        handled_fast_path = False
        user_is_hinglish = _is_hinglish_message(user_text)

        async with TwiggyMCPClient(mcp_url=mcp_url, bearer_token=bearer_token) as mcp:
            # Zero-LLM-call fast paths for simple deterministic turns (all guardrails still
            # execute through the real /mcp server and shared commerce service layer).
            if use_fast_paths:
                # Fast Path 0: Explicit "no" / "nahi" declines pending confirmation or override
                if (pending_conf_id or pending_budget_override) and user_rejected:
                    handled_fast_path = True
                    rejected_confirmation_this_turn = True
                    pending_conf_id = None
                    pending_conf_step = 0
                    pending_budget_override = False
                    final_text = (
                        "Theek hai, order place nahi kiya. Cart mein kuch badalna ho ya kuch "
                        "aur dekhna ho toh bataiye."
                        if user_is_hinglish
                        else "No problem, I won't place the order. Let me know if you'd like to "
                        "tweak your cart or try something else."
                    )

                # Fast Path 1: Explicit "yes" / "haan" to a pending preview or high-value step 2
                elif pending_conf_id and pending_conf_step in (1, 2) and user_confirmed:
                    handled_fast_path = True
                    if is_retry:
                        final_text = (
                            "Retry par order apne aap place nahi hota. Agar aap abhi bhi order "
                            "karna chahte hain, toh ek baar phir 'haan' ya 'yes' boliye."
                            if user_is_hinglish
                            else "I never place an order automatically on a retry. "
                            "Just reply 'yes' again if you'd still like me to place it."
                        )
                    else:
                        p_args = _merge_restrictions_into_args(
                            "place_order", {"confirmation_id": pending_conf_id}, extracted
                        )
                        yield _format_sse("tool_call", {"name": "place_order", "arguments": p_args})
                        t_tool = time.perf_counter()
                        p_res = await mcp.call_tool("place_order", p_args)
                        t_ms = round((time.perf_counter() - t_tool) * 1000.0, 1)
                        trace_entry = {
                            "name": "place_order",
                            "arguments": p_args,
                            "ok": bool(p_res.get("ok", False)),
                            "error_code": p_res.get("error_code"),
                            "duration_ms": t_ms,
                            "result": p_res,
                        }
                        tool_trace.append(trace_entry)
                        yield _format_sse("tool_result", trace_entry)
                        if p_res.get("ok") and p_res.get("order"):
                            pending_conf_id = None
                            pending_conf_step = 0
                            pending_budget_override = False
                            placed_order_this_turn = dict(p_res["order"])
                            yield _format_sse("order_update", {"order": p_res["order"]})
                            with get_session_factory()() as db:
                                u = db.get(User, user_id)
                                if u is not None:
                                    empty_cart = cart_service.view_cart(db, u)
                                    yield _format_sse(
                                        "cart_update",
                                        {"cart": empty_cart.model_dump(mode="json")},
                                    )
                            final_text = _format_order_placed_reply(
                                placed_order_this_turn, hinglish=user_is_hinglish
                            )
                        elif (
                            p_res.get("error_code") == "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED"
                            and p_res.get("second_confirmation_id")
                        ):
                            pending_conf_id = str(p_res["second_confirmation_id"])
                            pending_conf_step = 2
                            step2_issued_this_turn = True
                            final_text = _humanize_tool_error(p_res, hinglish=user_is_hinglish)
                        else:
                            if p_res.get("error_code") in (
                                "CONFIRMATION_EXPIRED",
                                "CONFIRMATION_INVALID",
                                "CONFIRMATION_ALREADY_USED",
                                "CART_CHANGED",
                            ):
                                pending_conf_id = None
                                pending_conf_step = 0
                            final_text = _humanize_tool_error(p_res, hinglish=user_is_hinglish)

                # Fast Path 2: User agreed to override profile default_budget
                elif (
                    pending_budget_override
                    and user_approved_budget_override
                    and not is_retry
                ):
                    handled_fast_path = True
                    pv_args = _merge_restrictions_into_args(
                        "preview_order", {"override_profile_budget": True}, extracted
                    )
                    yield _format_sse("tool_call", {"name": "preview_order", "arguments": pv_args})
                    t_tool = time.perf_counter()
                    pv_res = await mcp.call_tool("preview_order", pv_args)
                    t_ms = round((time.perf_counter() - t_tool) * 1000.0, 1)
                    trace_entry = {
                        "name": "preview_order",
                        "arguments": pv_args,
                        "ok": bool(pv_res.get("ok", False)),
                        "error_code": pv_res.get("error_code"),
                        "duration_ms": t_ms,
                        "result": pv_res,
                    }
                    tool_trace.append(trace_entry)
                    yield _format_sse("tool_result", trace_entry)
                    if pv_res.get("ok") and pv_res.get("confirmation_id"):
                        preview_called_this_turn = True
                        preview_succeeded_this_turn = True
                        pending_conf_id = str(pv_res["confirmation_id"])
                        pending_conf_step = 1
                        pending_budget_override = False
                        if pv_res.get("cart") is not None:
                            yield _format_sse("cart_update", {"cart": pv_res["cart"]})
                        final_text = _format_preview_reply(pv_res, hinglish=user_is_hinglish)
                    else:
                        final_text = _humanize_tool_error(pv_res, hinglish=user_is_hinglish)

                # Fast Path 3: Unclear "yes" after numbered suggestions (never order or clear cart)
                elif (
                    suggested_options
                    and pending_conf_step == 0
                    and user_confirmed
                    and parse_option_index(user_text) is None
                    and not is_cart_replace_confirmation(user_text)
                ):
                    handled_fast_path = True
                    opt_count = len(suggested_options)
                    nums = " or ".join(str(i) for i in range(1, opt_count + 1)) if opt_count <= 2 else f"1–{opt_count}"
                    if cart_had_items_before_turn:
                        final_text = (
                            f"Kripya ek number chuniye ({nums}) aur bataiye ki naya cart banana "
                            "hai ya purana rakhna hai."
                            if user_is_hinglish
                            else f"Which number would you like ({nums}) — and should I replace your "
                            "current cart or keep it?"
                        )
                    else:
                        final_text = (
                            f"Kripya ek number chuniye ({nums}) taaki main aapka preview bana sakoon."
                            if user_is_hinglish
                            else f"Just pick a number ({nums}) and I'll prepare your preview."
                        )

                # Fast Path 4: Picking "1", "2", "the second one", "replace with 2", or a dish name
                elif suggested_options and pending_conf_step == 0:
                    picked_idx = parse_option_index(user_text)
                    chosen: dict[str, Any] | None = None
                    if picked_idx is not None and 1 <= picked_idx <= len(suggested_options):
                        chosen = suggested_options[picked_idx - 1]
                    elif not is_followup_suggest_request(user_text):
                        chosen = _match_dish_name_selection(user_text, suggested_options)
                    if chosen is not None:
                        same_rest = (
                            not cart_had_items_before_turn
                            or cart_summary.restaurant_id == chosen.get("restaurant_id")
                        )
                        wants_replace = is_cart_replace_confirmation(user_text) or (
                            not same_rest and user_picked_replace
                        )
                        handled_fast_path = True
                        if cart_had_items_before_turn and not same_rest and not wants_replace:
                            searched_or_suggested_this_turn = True
                            cur_items = ", ".join(
                                f"{it.quantity}x {it.dish_name} (₹{it.line_total})"
                                for it in cart_summary.items
                            )
                            cur_rest = cart_summary.restaurant_name or cart_summary.restaurant_id
                            final_text = (
                                f"Aapke cart mein abhi {cur_items} ({cur_rest}) hai. "
                                f"Kya main ise {chosen['name']} (₹{chosen['price']}, "
                                f"{chosen['restaurant_name']}) se replace kar doon, ya purana cart rakhoon?"
                                if user_is_hinglish
                                else f"Your cart currently has {cur_items} from {cur_rest}. "
                                f"Would you like to replace it with {chosen['name']} "
                                f"(₹{chosen['price']}) from {chosen['restaurant_name']}, "
                                "or keep what you have?"
                            )
                        else:
                            add_args = _merge_restrictions_into_args(
                                "add_to_cart",
                                {
                                    "dish_id": chosen["id"],
                                    "quantity": 1,
                                    "mode": "add",
                                    "replace_cart": bool(
                                        cart_had_items_before_turn and wants_replace
                                    ),
                                },
                                extracted,
                            )
                            yield _format_sse("tool_call", {"name": "add_to_cart", "arguments": add_args})
                            t_tool = time.perf_counter()
                            add_res = await mcp.call_tool("add_to_cart", add_args)
                            add_ms = round((time.perf_counter() - t_tool) * 1000.0, 1)
                            add_entry = {
                                "name": "add_to_cart",
                                "arguments": add_args,
                                "ok": bool(add_res.get("ok", False)),
                                "error_code": add_res.get("error_code"),
                                "duration_ms": add_ms,
                                "result": add_res,
                            }
                            tool_trace.append(add_entry)
                            yield _format_sse("tool_result", add_entry)

                            if not add_res.get("ok"):
                                final_text = _humanize_tool_error(add_res, hinglish=user_is_hinglish)
                            else:
                                pending_conf_id = None
                                pending_conf_step = 0
                                pending_budget_override = False
                                if add_res.get("cart") is not None:
                                    yield _format_sse("cart_update", {"cart": add_res["cart"]})
                                pv_args = _merge_restrictions_into_args("preview_order", {}, extracted)
                                yield _format_sse(
                                    "tool_call", {"name": "preview_order", "arguments": pv_args}
                                )
                                t_pv = time.perf_counter()
                                pv_res = await mcp.call_tool("preview_order", pv_args)
                                pv_ms = round((time.perf_counter() - t_pv) * 1000.0, 1)
                                pv_entry = {
                                    "name": "preview_order",
                                    "arguments": pv_args,
                                    "ok": bool(pv_res.get("ok", False)),
                                    "error_code": pv_res.get("error_code"),
                                    "duration_ms": pv_ms,
                                    "result": pv_res,
                                }
                                tool_trace.append(pv_entry)
                                yield _format_sse("tool_result", pv_entry)
                                preview_called_this_turn = True
                                if pv_res.get("ok") and pv_res.get("confirmation_id"):
                                    preview_succeeded_this_turn = True
                                    pending_conf_id = str(pv_res["confirmation_id"])
                                    pending_conf_step = 1
                                    pending_budget_override = False
                                    if pv_res.get("cart") is not None:
                                        yield _format_sse("cart_update", {"cart": pv_res["cart"]})
                                    final_text = _format_preview_reply(
                                        pv_res, hinglish=user_is_hinglish
                                    )
                                elif (
                                    pv_res.get("error_code") == "BUDGET_EXCEEDED"
                                    and pv_res.get("exceeds_profile_budget")
                                ):
                                    pending_budget_override = True
                                    final_text = _humanize_tool_error(
                                        pv_res, hinglish=user_is_hinglish
                                    )
                                else:
                                    final_text = _humanize_tool_error(
                                        pv_res, hinglish=user_is_hinglish
                                    )

                # Fast Path 5: Follow-ups like "suggest it" / "show the menu" using previous search
                if (
                    not handled_fast_path
                    and pending_conf_step == 0
                    and is_followup_suggest_request(user_text)
                    and recent_searched_restaurants
                ):
                    handled_fast_path = True
                    searched_or_suggested_this_turn = True
                    picked_rests = _select_restaurants_for_menus(
                        recent_searched_restaurants, requested_meal, limit=5
                    )
                    menu_results: list[dict[str, Any]] = []
                    for rest in picked_rests:
                        m_args = _build_menu_call_args(
                            str(rest["id"]),
                            recent_search_args,
                            extracted,
                            user_default_budget,
                        )
                        yield _format_sse("tool_call", {"name": "get_menu", "arguments": m_args})
                        t_menu = time.perf_counter()
                        m_res = await mcp.call_tool("get_menu", m_args)
                        m_ms = round((time.perf_counter() - t_menu) * 1000.0, 1)
                        m_entry = {
                            "name": "get_menu",
                            "arguments": m_args,
                            "ok": bool(m_res.get("ok", False)),
                            "error_code": m_res.get("error_code"),
                            "duration_ms": m_ms,
                            "result": m_res,
                        }
                        tool_trace.append(m_entry)
                        yield _format_sse("tool_result", m_entry)
                        if m_res.get("ok"):
                            menu_results.append(m_res)
                            if len(menu_results) >= 2 and any(
                                d.get("is_safe_for_user", d.get("is_safe", True))
                                for d in (m_res.get("dishes") or [])
                            ):
                                break
                    final_text = _build_suggestions_reply_from_menus(
                        menu_results,
                        cart_summary=cart_summary,
                        preferred_meal=requested_meal,
                        requested_dish=requested_dish,
                        search_results=[{"ok": True, "restaurants": recent_searched_restaurants}],
                        preferred_budget=effective_preferred_budget,
                    )

            if not handled_fast_path:
                tools = await mcp.list_tools()
                empty_reply_retries = 0
                active_system_prompt = system_prompt

                for _step in range(MAX_TOOL_ITERATIONS):
                    status_queue: asyncio.Queue[str] = asyncio.Queue()
                    ctx_token = retry_status_notifier.set(status_queue.put_nowait)
                    try:
                        complete_task = asyncio.create_task(
                            provider.complete(
                                system_prompt=active_system_prompt,
                                messages=llm_messages,
                                tools=tools,
                            )
                        )
                        while not complete_task.done():
                            status_task = asyncio.create_task(status_queue.get())
                            done_set, _ = await asyncio.wait(
                                {complete_task, status_task},
                                return_when=asyncio.FIRST_COMPLETED,
                            )
                            if status_task in done_set:
                                yield _format_sse("status", {"message": status_task.result()})
                            else:
                                status_task.cancel()
                        while not status_queue.empty():
                            yield _format_sse("status", {"message": status_queue.get_nowait()})
                        llm_resp = await complete_task
                    finally:
                        retry_status_notifier.reset(ctx_token)

                    total_input_tokens += llm_resp.input_tokens
                    total_output_tokens += llm_resp.output_tokens
                    total_cost_usd += llm_resp.estimated_cost_usd

                    if not llm_resp.tool_calls:
                        candidate_text = llm_resp.text.strip()
                        has_catalog_tool = any(
                            t["name"] in ("search_restaurants", "get_menu") and t["ok"]
                            for t in tool_trace
                        )
                        has_action_tool = any(
                            t["name"]
                            in (
                                "add_to_cart",
                                "preview_order",
                                "place_order",
                                "track_order",
                                "cancel_order",
                                "view_cart",
                            )
                            and (
                                t["ok"]
                                or t["name"] in ("preview_order", "place_order", "track_order", "cancel_order", "view_cart")
                                or t.get("error_code")
                                in (
                                    "BUDGET_EXCEEDED",
                                    "ALLERGEN_VIOLATION",
                                    "UNSUPPORTED_ALLERGEN",
                                    "ALLERGEN_DATA_MISSING",
                                    "DIET_VIOLATION",
                                    "DISLIKED_FOOD_BLOCKED",
                                    "RESTAURANT_CLOSED",
                                    "CROSS_CITY_ORDER_NOT_ALLOWED",
                                )
                            )
                            for t in tool_trace
                        )
                        needs_code_search = (
                            not has_catalog_tool
                            and not has_action_tool
                            and (
                                (candidate_text and _looks_like_dish_or_menu_claim(candidate_text))
                                or (
                                    use_fast_paths
                                    and _is_food_search_request(
                                        user_text,
                                        requested_meal=requested_meal,
                                        requested_dish=requested_dish,
                                        extracted=extracted,
                                        cart_had_items=cart_had_items_before_turn,
                                    )
                                )
                            )
                        )

                        if needs_code_search:
                            logger.warning(
                                "Discarding ungrounded LLM reply with 0 catalog tool calls; "
                                "running MCP search_restaurants in code"
                            )
                            searched_or_suggested_this_turn = True
                            s_base: dict[str, Any] = {
                                "open_only": True,
                                "limit": 50 if requested_meal == "snack" else 10,
                            }
                            if requested_dish:
                                s_base["query"] = requested_dish
                            s_args = _merge_restrictions_into_args(
                                "search_restaurants", s_base, extracted
                            )
                            yield _format_sse(
                                "tool_call", {"name": "search_restaurants", "arguments": s_args}
                            )
                            t_sr = time.perf_counter()
                            s_res = await mcp.call_tool("search_restaurants", s_args)
                            s_ms = round((time.perf_counter() - t_sr) * 1000.0, 1)
                            s_entry = {
                                "name": "search_restaurants",
                                "arguments": s_args,
                                "ok": bool(s_res.get("ok", False)),
                                "error_code": s_res.get("error_code"),
                                "duration_ms": s_ms,
                                "result": s_res,
                            }
                            tool_trace.append(s_entry)
                            yield _format_sse("tool_result", s_entry)

                            raw_candidates = _build_suggested_dishes_for_turn(
                                tool_trace,
                                assistant_text="Here are safe options matching your request:",
                                preferred_meal=requested_meal,
                                requested_dish=requested_dish,
                                preferred_budget=effective_preferred_budget,
                                limit=3,
                            )
                            verified_now = _recheck_suggested_dishes_in_db(
                                user_id, raw_candidates, extracted
                            )
                            if not verified_now and s_res.get("ok"):
                                open_rests = [
                                    r
                                    for r in (s_res.get("restaurants") or [])
                                    if r.get("is_open", True)
                                ]
                                for rest in _select_restaurants_for_menus(
                                    open_rests, requested_meal, limit=2
                                ):
                                    m_args = _build_menu_call_args(
                                        str(rest["id"]),
                                        s_args,
                                        extracted,
                                        user_default_budget,
                                    )
                                    yield _format_sse(
                                        "tool_call", {"name": "get_menu", "arguments": m_args}
                                    )
                                    t_gm = time.perf_counter()
                                    m_res = await mcp.call_tool("get_menu", m_args)
                                    m_ms = round((time.perf_counter() - t_gm) * 1000.0, 1)
                                    m_entry = {
                                        "name": "get_menu",
                                        "arguments": m_args,
                                        "ok": bool(m_res.get("ok", False)),
                                        "error_code": m_res.get("error_code"),
                                        "duration_ms": m_ms,
                                        "result": m_res,
                                    }
                                    tool_trace.append(m_entry)
                                    yield _format_sse("tool_result", m_entry)
                                raw_candidates = _build_suggested_dishes_for_turn(
                                    tool_trace,
                                    assistant_text="Here are safe options matching your request:",
                                    preferred_meal=requested_meal,
                                    requested_dish=requested_dish,
                                    preferred_budget=effective_preferred_budget,
                                    limit=3,
                                )
                                verified_now = _recheck_suggested_dishes_in_db(
                                    user_id, raw_candidates, extracted
                                )

                            if verified_now:
                                final_text = _build_grounded_reply_from_verified_dishes(
                                    verified_now,
                                    cart_summary=cart_summary,
                                    requested_dish=requested_dish,
                                )
                            else:
                                with get_session_factory()() as db:
                                    u_row = db.get(User, user_id)
                                    u_city = u_row.city if u_row is not None else "your city"
                                final_text = _build_grounded_no_match_reply(
                                    u_city,
                                    requested_dish=requested_dish,
                                    unsupported_allergens=active_unsupported_allergens,
                                )
                            break

                        if candidate_text:
                            final_text = candidate_text
                            break

                        logger.warning(
                            "Empty LLM reply finish_reason=%s content_len=0 tool_calls=0 "
                            "input_tokens=%d output_tokens=%d reasoning_tokens=%d",
                            llm_resp.finish_reason or "unknown",
                            llm_resp.input_tokens,
                            llm_resp.output_tokens,
                            llm_resp.reasoning_tokens,
                        )
                        if empty_reply_retries < 1:
                            empty_reply_retries += 1
                            active_system_prompt = (
                                system_prompt
                                + "\nIMPORTANT: Never return an empty reply. Either call "
                                "`get_menu` on the top open restaurant from search results "
                                "or give up to 3 safe numbered dish suggestions."
                            )
                            continue

                        # Still empty after retry: build suggestions deterministically in code
                        # from tool results (checking ALL open restaurants from search_restaurants).
                        menu_results = [
                            t["result"]
                            for t in tool_trace
                            if t["name"] == "get_menu" and t["ok"]
                        ]
                        search_results_trace = [
                            t["result"]
                            for t in tool_trace
                            if t["name"] == "search_restaurants" and t["ok"]
                        ]
                        if not menu_results:
                            fallback_rests: list[dict[str, Any]] = []
                            fallback_search_args: dict[str, Any] = {}
                            for t in reversed(tool_trace):
                                if t["name"] == "search_restaurants" and t["ok"]:
                                    rests = [
                                        r
                                        for r in (t["result"].get("restaurants") or [])
                                        if r.get("is_open", True)
                                    ]
                                    if rests:
                                        fallback_rests = rests
                                        fallback_search_args = dict(t["arguments"] or {})
                                        break
                            if not fallback_rests and recent_searched_restaurants:
                                fallback_rests = recent_searched_restaurants
                                fallback_search_args = recent_search_args

                            for rest in _select_restaurants_for_menus(
                                fallback_rests, requested_meal, limit=5
                            ):
                                searched_or_suggested_this_turn = True
                                m_args = _build_menu_call_args(
                                    str(rest["id"]),
                                    fallback_search_args,
                                    extracted,
                                    user_default_budget,
                                )
                                yield _format_sse(
                                    "tool_call", {"name": "get_menu", "arguments": m_args}
                                )
                                t_menu = time.perf_counter()
                                m_res = await mcp.call_tool("get_menu", m_args)
                                m_ms = round((time.perf_counter() - t_menu) * 1000.0, 1)
                                m_entry = {
                                    "name": "get_menu",
                                    "arguments": m_args,
                                    "ok": bool(m_res.get("ok", False)),
                                    "error_code": m_res.get("error_code"),
                                    "duration_ms": m_ms,
                                    "result": m_res,
                                }
                                tool_trace.append(m_entry)
                                yield _format_sse("tool_result", m_entry)
                                if m_res.get("ok"):
                                    menu_results.append(m_res)
                                    if requested_dish:
                                        found_req = any(
                                            d.get("is_safe_for_user", d.get("is_safe", True))
                                            and requested_dish in str(d.get("name") or "").lower()
                                            for d in (m_res.get("dishes") or [])
                                        )
                                        if found_req and len(menu_results) >= 2:
                                            break
                                    elif len(menu_results) >= 2:
                                        break

                        if menu_results or search_results_trace:
                            final_text = _build_suggestions_reply_from_menus(
                                menu_results,
                                cart_summary=cart_summary,
                                preferred_meal=requested_meal,
                                requested_dish=requested_dish,
                                search_results=search_results_trace,
                                preferred_budget=effective_preferred_budget,
                            )
                        elif placed_order_this_turn is not None:
                            final_text = _format_order_placed_reply(placed_order_this_turn)
                        elif preview_succeeded_this_turn:
                            last_pv = next(
                                (
                                    t["result"]
                                    for t in reversed(tool_trace)
                                    if t["name"] == "preview_order" and t["ok"]
                                ),
                                None,
                            )
                            final_text = (
                                _format_preview_reply(last_pv)
                                if last_pv
                                else "Your cart preview is ready. Reply 'yes' to place this order."
                            )
                        else:
                            final_text = (
                                "I couldn't find matching dishes for that request. "
                                "Could you tell me what dish or cuisine you'd like?"
                            )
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

                        # When the user explicitly named a dish (e.g. "biryani"), ensure
                        # search_restaurants checks all open restaurants in the city by dish query
                        # rather than filtering only by a cuisine with the same name.
                        if tc.name == "search_restaurants" and requested_dish:
                            if not args.get("query"):
                                args["query"] = requested_dish
                            cuisine_val = str(args.get("cuisine") or "").strip().lower()
                            if cuisine_val and cuisine_val == requested_dish.lower():
                                args.pop("cuisine", None)
                            if int(args.get("limit") or 10) < 10:
                                args["limit"] = 10
                        elif tc.name == "search_restaurants" and requested_meal == "snack":
                            q_val = str(args.get("query") or "").strip().lower()
                            if q_val in (
                                "snack",
                                "snacks",
                                "evening snack",
                                "evening snacks",
                                "nashta",
                                "nasta",
                            ):
                                args.pop("query", None)
                            c_val = str(args.get("cuisine") or "").strip().lower()
                            if c_val and classify_cuisine_meal_category(c_val) != "snack":
                                args.pop("cuisine", None)
                            args["open_only"] = True
                            args["limit"] = 50

                        # Code-level profile budget override gate on preview_order.
                        if (
                            tc.name == "preview_order"
                            and args.get("override_profile_budget")
                            and not (pending_budget_override and user_approved_budget_override)
                        ):
                            args["override_profile_budget"] = False

                        # Never repeat a tool call that already ran in this turn (or prior failed retry).
                        sig = _tool_signature(tc.name, args)
                        if sig in executed_by_sig:
                            logger.info("Skipping duplicate tool call name=%s", tc.name)
                            cached_result = _compact_tool_result_for_llm(
                                tc.name,
                                executed_by_sig[sig],
                                preferred_meal=requested_meal,
                                requested_dish=requested_dish,
                                preferred_budget=effective_preferred_budget,
                            )
                            cached_result["already_executed"] = True
                            cached_result["note"] = (
                                "This exact tool call already ran; do not repeat it. Proceed to the next step."
                            )
                            llm_messages.append(
                                {
                                    "role": "tool",
                                    "tool_call_id": tc.id,
                                    "name": tc.name,
                                    "content": json.dumps(cached_result, default=str),
                                }
                            )
                            continue

                        yield _format_sse("tool_call", {"name": tc.name, "arguments": args})

                        # Code-level gates on add_to_cart(replace_cart=True) and place_order
                        # (NEVER relies on LLM self-restraint).
                        blocked_result: dict[str, Any] | None = None
                        if (
                            tc.name == "add_to_cart"
                            and args.get("replace_cart") is True
                            and cart_had_items_before_turn
                            and not user_picked_replace
                        ):
                            searched_or_suggested_this_turn = True
                            blocked_result = {
                                "ok": False,
                                "error_code": "CART_REPLACE_CONFIRMATION_REQUIRED",
                                "message": (
                                    "Never clear or replace the user's existing cart without their "
                                    "explicit choice. Search first, show 2-3 real safe suggestions, "
                                    "list the current cart items, and offer replace vs add/keep choices."
                                ),
                            }
                        elif tc.name == "place_order":
                            if placed_order_this_turn is not None:
                                blocked_result = {
                                    "ok": False,
                                    "error_code": "ORDER_ALREADY_PLACED",
                                    "message": (
                                        "An order was already placed in this turn and will not be repeated."
                                    ),
                                }
                            elif is_retry:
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

                        t_tool = time.perf_counter()
                        if blocked_result is not None:
                            result = blocked_result
                        else:
                            result = await mcp.call_tool(tc.name, args)
                        tool_duration_ms = round((time.perf_counter() - t_tool) * 1000.0, 1)

                        # Update server-side confirmation state based on real MCP tool output.
                        if tc.name in ("search_restaurants", "get_menu"):
                            searched_or_suggested_this_turn = True

                        if tc.name == "add_to_cart":
                            if result.get("ok"):
                                pending_conf_id = None
                                pending_conf_step = 0
                                pending_budget_override = False
                                # Cart mutated: allow fresh view_cart / preview_order afterwards.
                                for stale_sig in [
                                    k
                                    for k in executed_by_sig
                                    if k.startswith(("view_cart:", "preview_order:"))
                                ]:
                                    executed_by_sig.pop(stale_sig, None)
                                if result.get("cart") is not None:
                                    yield _format_sse("cart_update", {"cart": result["cart"]})
                            elif result.get("error_code") == "CART_RESTAURANT_CONFLICT":
                                searched_or_suggested_this_turn = True

                        elif tc.name == "view_cart" and result.get("ok"):
                            if result.get("cart") is not None:
                                yield _format_sse("cart_update", {"cart": result["cart"]})

                        elif tc.name == "preview_order":
                            preview_called_this_turn = True
                            if result.get("ok") and result.get("confirmation_id"):
                                preview_succeeded_this_turn = True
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
                                step2_issued_this_turn = True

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
                            "duration_ms": tool_duration_ms,
                            "result": result,
                        }
                        tool_trace.append(trace_entry)
                        if blocked_result is None:
                            executed_by_sig[sig] = result
                            _cache_turn_tool(turn_key, trace_entry)
                        yield _format_sse("tool_result", trace_entry)

                        compact_for_llm = _compact_tool_result_for_llm(
                            tc.name,
                            result,
                            preferred_meal=requested_meal,
                            requested_dish=requested_dish,
                            preferred_budget=effective_preferred_budget,
                        )
                        llm_messages.append(
                            {
                                "role": "tool",
                                "tool_call_id": tc.id,
                                "name": tc.name,
                                "content": json.dumps(compact_for_llm, default=str),
                            }
                        )
                else:
                    menu_results = [
                        t["result"]
                        for t in tool_trace
                        if t["name"] == "get_menu" and t["ok"]
                    ]
                    if menu_results:
                        final_text = _build_suggestions_reply_from_menus(
                            menu_results,
                            cart_summary=cart_summary,
                            preferred_meal=requested_meal,
                            preferred_budget=effective_preferred_budget,
                        )
                    else:
                        final_text = (
                            "I ran the checks above. Could you tell me which dish or "
                            "cuisine you'd like to see?"
                        )

            # Code-level snack enforcer: when the user asks for snacks, search ALL open
            # restaurants in their city, show ONLY snack dishes when any safe snack exists
            # (never thali/biryani/rice/curry meals), and if no safe snack exists explain
            # why and label safe meals under "Alternatives:".
            has_action_after_mcp = any(
                t.get("ok")
                and t.get("name")
                in (
                    "add_to_cart",
                    "preview_order",
                    "place_order",
                    "track_order",
                    "cancel_order",
                    "view_cart",
                )
                for t in tool_trace
            )
            if (
                requested_meal == "snack"
                and not requested_dish
                and not preview_succeeded_this_turn
                and placed_order_this_turn is None
                and not has_action_after_mcp
            ):
                searched_or_suggested_this_turn = True
                searched_full_city = any(
                    t.get("name") == "search_restaurants"
                    and t.get("ok")
                    and not (t.get("arguments") or {}).get("query")
                    and not (t.get("arguments") or {}).get("cuisine")
                    and int((t.get("arguments") or {}).get("limit") or 10) >= 50
                    for t in tool_trace
                )
                base_sr_args: dict[str, Any] = {"open_only": True, "limit": 50}
                if effective_preferred_budget is not None:
                    base_sr_args["max_dish_price"] = effective_preferred_budget
                sr_args = _merge_restrictions_into_args(
                    "search_restaurants", base_sr_args, extracted
                )
                if not searched_full_city:
                    yield _format_sse(
                        "tool_call", {"name": "search_restaurants", "arguments": sr_args}
                    )
                    t_sr = time.perf_counter()
                    sr_res = await mcp.call_tool("search_restaurants", sr_args)
                    sr_ms = round((time.perf_counter() - t_sr) * 1000.0, 1)
                    sr_entry = {
                        "name": "search_restaurants",
                        "arguments": sr_args,
                        "ok": bool(sr_res.get("ok", False)),
                        "error_code": sr_res.get("error_code"),
                        "duration_ms": sr_ms,
                        "result": sr_res,
                    }
                    tool_trace.append(sr_entry)
                    yield _format_sse("tool_result", sr_entry)

                cur_verified = _recheck_suggested_dishes_in_db(
                    user_id,
                    _collect_safe_dishes_from_trace(tool_trace),
                    extracted,
                    enforce_profile_budget=True,
                )
                cur_snacks = [
                    d
                    for d in cur_verified
                    if classify_dish_meal_category(str(d["name"]), d.get("cuisine")) == "snack"
                ]

                if not cur_snacks:
                    fetched_menu_ids = {
                        str((t.get("arguments") or {}).get("restaurant_id") or "")
                        for t in tool_trace
                        if t.get("name") == "get_menu" and t.get("ok")
                    }
                    snack_rest_ids = [
                        rid
                        for rid in _find_open_snack_restaurants_in_db(user_id, extracted)
                        if rid not in fetched_menu_ids
                    ]
                    for rid in snack_rest_ids[:3]:
                        m_args = _build_menu_call_args(
                            rid, sr_args, extracted, user_default_budget
                        )
                        yield _format_sse(
                            "tool_call", {"name": "get_menu", "arguments": m_args}
                        )
                        t_gm = time.perf_counter()
                        m_res = await mcp.call_tool("get_menu", m_args)
                        m_ms = round((time.perf_counter() - t_gm) * 1000.0, 1)
                        m_entry = {
                            "name": "get_menu",
                            "arguments": m_args,
                            "ok": bool(m_res.get("ok", False)),
                            "error_code": m_res.get("error_code"),
                            "duration_ms": m_ms,
                            "result": m_res,
                        }
                        tool_trace.append(m_entry)
                        yield _format_sse("tool_result", m_entry)

                    cur_verified = _recheck_suggested_dishes_in_db(
                        user_id,
                        _collect_safe_dishes_from_trace(tool_trace),
                        extracted,
                        enforce_profile_budget=True,
                    )
                    cur_snacks = [
                        d
                        for d in cur_verified
                        if classify_dish_meal_category(str(d["name"]), d.get("cuisine"))
                        == "snack"
                    ]

                if cur_snacks:
                    picked_snacks = _dedupe_and_sort_verified_dishes(
                        cur_snacks,
                        preferred_budget=effective_preferred_budget,
                        limit=3,
                    )
                    enforced_snack_cards = picked_snacks
                    low_final = (final_text or "").lower()
                    mentions_meal_dish = bool(
                        re.search(
                            r"\b(?:thali|biryani|fried rice|jeera rice|lemon rice|curry|"
                            r"khichdi|dosa|idli|paratha|dal makhani|kadai paneer|"
                            r"butter chicken|rogan josh|noodles|manchurian)\b",
                            low_final,
                        )
                    )
                    mentions_any_snack = any(
                        str(d["name"]).lower() in low_final
                        or (
                            len(_base_dish_name(str(d["name"]))) >= 3
                            and _base_dish_name(str(d["name"])) in low_final
                        )
                        for d in picked_snacks
                    )
                    if (
                        mentions_meal_dish
                        or not mentions_any_snack
                        or "alternatives" in low_final
                        or "no safe snack" in low_final
                    ):
                        final_text = _build_grounded_reply_from_verified_dishes(
                            picked_snacks,
                            cart_summary=cart_summary,
                            preferred_meal="snack",
                        )
                else:
                    u_city, snack_reason = _diagnose_no_snack_reason_in_db(user_id, extracted)
                    meal_pool = [
                        d
                        for d in cur_verified
                        if classify_dish_meal_category(str(d["name"]), d.get("cuisine"))
                        == "main_meal"
                    ]
                    if not meal_pool:
                        meal_pool = list(cur_verified)
                    picked_alts = _dedupe_and_sort_verified_dishes(
                        meal_pool,
                        preferred_budget=effective_preferred_budget,
                        limit=3,
                    )
                    if picked_alts:
                        enforced_snack_cards = [
                            {**d, "is_alternative": True} for d in picked_alts
                        ]
                        final_text = _build_grounded_reply_from_verified_dishes(
                            enforced_snack_cards,
                            cart_summary=cart_summary,
                            preferred_meal="snack",
                            no_match_reason=snack_reason,
                            city=u_city,
                        )
                    else:
                        enforced_snack_cards = []
                        final_text = (
                            f"No safe snacks or alternative meals are available across open "
                            f"restaurants in {u_city} because of {snack_reason}. "
                            "You can relax your budget, ETA, or spice limit if you'd like — "
                            "I never relax diet or allergy rules."
                        )
    except LLMServiceBusyError as exc:
        logger.warning(
            "Genie turn busy provider=%s model=%s status=%s",
            exc.provider,
            exc.model,
            exc.status_code,
        )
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
    except LLMProviderError as exc:
        logger.error(
            "Genie turn provider error provider=%s model=%s status=%s",
            exc.provider,
            exc.model,
            exc.status_code,
        )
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
                    "code": "AI_SERVICE_UNAVAILABLE",
                    "retryable": True,
                    "message": "The AI service is temporarily unavailable. Please try again shortly",
                },
            )
            return
    except Exception:
        logger.exception("Unexpected error during Genie turn")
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
                    "message": "The AI service is temporarily unavailable. Please try again shortly",
                },
            )
            return

    _TURN_TOOL_CACHE.pop(turn_key, None)

    # Rule 6: If Genie searched/suggested dishes or asked about replacing the cart without
    # completing a fresh preview_order or high-value step-2 handoff in this turn, invalidate
    # any earlier pending confirmation so a subsequent "yes" can NEVER place an order.
    invalidate_stale_confirmation = (
        rejected_confirmation_this_turn
        or ((pending_conf_id is not None or pending_budget_override) and user_rejected)
        or (
            searched_or_suggested_this_turn
            and not preview_succeeded_this_turn
            and not step2_issued_this_turn
            and placed_order_this_turn is None
        )
    )
    if invalidate_stale_confirmation:
        pending_conf_id = None
        pending_conf_step = 0
        pending_budget_override = False

    if enforced_snack_cards is not None:
        suggested_dishes_for_ui = enforced_snack_cards
    else:
        raw_suggested_dishes = _build_suggested_dishes_for_turn(
            tool_trace,
            assistant_text=final_text,
            preferred_meal=requested_meal,
            requested_dish=requested_dish,
            preferred_budget=effective_preferred_budget,
            preview_succeeded=preview_succeeded_this_turn,
            placed_order=placed_order_this_turn,
            limit=3,
        )
        suggested_dishes_for_ui = _recheck_suggested_dishes_in_db(
            user_id, raw_suggested_dishes, extracted
        )

    # Final grounding check: never emit invented dishes/prices/ETAs/spice in text, and
    # never claim unknown/untracked allergens prove a dish is safe!
    has_non_search_action = any(
        t.get("name")
        in (
            "add_to_cart",
            "preview_order",
            "place_order",
            "track_order",
            "cancel_order",
            "view_cart",
        )
        and (
            t.get("ok")
            or t.get("name") in ("preview_order", "place_order", "track_order", "cancel_order", "view_cart")
            or t.get("error_code")
            in (
                "BUDGET_EXCEEDED",
                "ALLERGEN_VIOLATION",
                "UNSUPPORTED_ALLERGEN",
                "ALLERGEN_DATA_MISSING",
                "DIET_VIOLATION",
                "DISLIKED_FOOD_BLOCKED",
                "RESTAURANT_CLOSED",
                "CROSS_CITY_ORDER_NOT_ALLOWED",
            )
        )
        for t in tool_trace
    )
    if (
        active_unsupported_allergens
        and not preview_succeeded_this_turn
        and placed_order_this_turn is None
    ):
        suggested_dishes_for_ui = []
        low_ft = (final_text or "").lower()
        acknowledges_untracked = any(
            k in low_ft
            for k in (
                "cannot verify",
                "can't verify",
                "cannot guarantee",
                "can't guarantee",
                "untracked",
                "not tracked",
                "only tracks",
                "unknown allergen",
            )
        )
        if not acknowledges_untracked or _looks_like_dish_or_menu_claim(final_text):
            with get_session_factory()() as db:
                u_obj = db.get(User, user_id)
                u_city = u_obj.city if u_obj is not None else "your city"
            final_text = _build_grounded_no_match_reply(
                u_city,
                requested_dish=requested_dish,
                unsupported_allergens=active_unsupported_allergens,
            )
    elif (
        not preview_succeeded_this_turn
        and placed_order_this_turn is None
        and not has_non_search_action
    ):
        if suggested_dishes_for_ui and _reply_has_ungrounded_claims(
            final_text, suggested_dishes_for_ui
        ):
            logger.warning("Replacing ungrounded dish prose with verified tool-result summary")
            final_text = _build_grounded_reply_from_verified_dishes(
                suggested_dishes_for_ui,
                cart_summary=cart_summary,
                requested_dish=requested_dish,
            )
        elif not suggested_dishes_for_ui and _looks_like_dish_or_menu_claim(final_text):
            logger.warning("Discarding ungrounded dish prose when 0 verified tool dishes exist")
            with get_session_factory()() as db:
                u_obj = db.get(User, user_id)
                u_city = u_obj.city if u_obj is not None else "your city"
            final_text = _build_grounded_no_match_reply(
                u_city,
                requested_dish=requested_dish,
                unsupported_allergens=active_unsupported_allergens,
            )

    # Ensure no internal API parameters or technical instructions leak into conversational replies.
    sanitized_final = _sanitize_conversational_reply(final_text)
    if sanitized_final:
        final_text = sanitized_final

    # Stream final assistant text in readable chunks for responsive UI rendering.
    chunk_size = 24
    for i in range(0, len(final_text), chunk_size):
        yield _format_sse("token", {"text": final_text[i : i + chunk_size]})

    latency_ms = round((time.perf_counter() - started) * 1000.0, 1)

    # Persist assistant reply and updated session confirmation state.
    with get_session_factory()() as db:
        chat_session = db.get(ChatSession, session_id)
        if chat_session is not None:
            now = utcnow()
            chat_session.pending_confirmation_id = pending_conf_id
            chat_session.pending_confirmation_step = pending_conf_step
            chat_session.pending_budget_override_needed = pending_budget_override
            chat_session.updated_at = now
            if invalidate_stale_confirmation:
                db.execute(
                    update(OrderConfirmation)
                    .where(
                        OrderConfirmation.user_id == user_id,
                        OrderConfirmation.consumed_at.is_(None),
                        OrderConfirmation.expires_at > now,
                    )
                    .values(expires_at=now)
                )
            assistant_msg = ChatMessage(
                session_id=chat_session.id,
                role="assistant",
                content=final_text,
                tool_calls=tool_trace or None,
                created_at=now,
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
            "suggested_dishes": suggested_dishes_for_ui,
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
    # Starting a New Chat clears any chat-stated budget while keeping the user's profile budget.
    cart_service.reset_chat_budget(session, user)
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
