from __future__ import annotations

from fastapi.testclient import TestClient

from app.agent.genie import (
    _format_order_placed_reply,
    _format_preview_reply,
    _humanize_tool_error,
    _is_hinglish_message,
    _sanitize_conversational_reply,
)
from tests.conftest import auth_headers


def test_tts_endpoints_are_removed(client: TestClient) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
    ).json()["token"]

    assert client.get("/api/tts/status", headers=auth_headers(tok)).status_code == 404
    assert (
        client.post("/api/tts", json={"text": "Hello"}, headers=auth_headers(tok)).status_code
        == 404
    )


def test_conversational_humanization() -> None:
    # Internal API parameters and tool instructions never leak in Genie prose
    sanitized = _sanitize_conversational_reply(
        "Your cart is ₹286, which is ₹86 above your usual budget. "
        "Ask the user to confirm exceeding their budget and pass override_profile_budget=True. "
        "Or call `preview_order` with confirmation_id=conf_123."
    )
    assert "override_profile_budget" not in sanitized
    assert "preview_order" not in sanitized
    assert "confirmation_id" not in sanitized
    assert "₹286" in sanitized

    # Humanized budget error (English + Hinglish)
    budget_err = {
        "error_code": "BUDGET_EXCEEDED",
        "exceeds_profile_budget": True,
        "total_rupees": 286,
        "default_budget": 200,
    }
    en_msg = _humanize_tool_error(budget_err, hinglish=False)
    assert "Your cart is ₹286, which is ₹86 above your usual ₹200 budget." in en_msg
    assert "override_profile_budget" not in en_msg

    hi_msg = _humanize_tool_error(budget_err, hinglish=True)
    assert "₹286" in hi_msg and "₹86" in hi_msg and "₹200" in hi_msg
    assert "override_profile_budget" not in hi_msg

    # Hinglish detection + natural preview / order replies
    assert _is_hinglish_message("Kuch teekha mangwao 300 ke andar") is True
    assert _is_hinglish_message("Order something spicy under 300") is False

    pv = {
        "cart": {
            "items": [{"quantity": 1, "dish_name": "Masala Dosa", "line_total": 180}],
            "restaurant_name": "Dosa Co",
            "total_rupees": 180,
            "estimated_eta_minutes": 24,
        },
        "requires_high_value_ack": False,
    }
    assert "Here's your cart preview" in _format_preview_reply(pv, hinglish=False)
    assert "Yeh raha aapka cart preview" in _format_preview_reply(pv, hinglish=True)

    ord_data = {
        "id": "ORD-123456",
        "items": [{"quantity": 1, "dish_name": "Masala Dosa"}],
        "restaurant_name": "Dosa Co",
        "total_rupees": 180,
        "eta_minutes": 24,
    }
    assert "All set!" in _format_order_placed_reply(ord_data, hinglish=False)
    assert "Ho gaya!" in _format_order_placed_reply(ord_data, hinglish=True)


def test_commerce_budget_and_restaurant_conflict_messages_are_conversational(
    client: TestClient,
) -> None:
    tok = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 200},
    ).json()["token"]

    # Add D0001 (₹343 veg) -> preview_order exceeds ₹200 profile default budget
    add_r = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=auth_headers(tok),
    )
    assert add_r.status_code == 200

    pv = client.post("/api/orders/preview", json={}, headers=auth_headers(tok))
    assert pv.status_code == 422
    body = pv.json()
    assert body["error_code"] == "BUDGET_EXCEEDED"
    assert body["exceeds_profile_budget"] is True
    assert "override_profile_budget" not in body["message"]
    assert "₹343" in body["message"]
    assert "₹143" in body["message"]
    assert "usual ₹200 budget" in body["message"]
