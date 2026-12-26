import uuid

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ChatSession, Dish, Restaurant
from app.services.geo import CITY_CENTROIDS
from tests.conftest import auth_headers
from tests.test_mcp_server import _extract_payload, live_server_url  # noqa: F401


def _signup_user(client: TestClient, email: str, city: str = "Bengaluru") -> str:
    resp = client.post(
        "/api/auth/signup",
        json={
            "email": email,
            "password": "password123",
            "name": "Pref User",
            "city": city,
            "diet": "veg",
            "allergens": [],
        },
    )
    assert resp.status_code == 201, resp.text
    assert resp.json()["user"]["preferences_configured"] is False
    return resp.json()["token"]


def test_allergen_mapping_unmatched_warning_and_location_fallback(client: TestClient) -> None:
    token = _signup_user(client, "pref1@example.com", city="Bengaluru")

    # 1. Alias mapping ("milk" -> dairy, "prawns" -> shellfish) + unmatched ("sesame", "mustard")
    #    + far-away coordinates (Mumbai coords while city=Bengaluru -> falls back to Bengaluru default)
    upd = client.put(
        "/api/profile",
        json={
            "city": "Bengaluru",
            "address": "Indiranagar",
            "diet": "veg",
            "allergens": ["peanut"],
            "allergen_text": "milk, prawns, sesame, mustard",
            "disliked_foods_text": "Mushroom, Paneer",
            "lat": 19.076,
            "lng": 72.8777,
        },
        headers=auth_headers(token),
    )
    assert upd.status_code == 200, upd.text
    body = upd.json()

    assert body["allergens"] == ["dairy", "peanut", "shellfish"]
    assert body["unmatched_allergens"] == ["sesame", "mustard"]
    assert body["disliked_foods"] == ["mushroom", "paneer"]
    assert body["preferences_configured"] is True
    assert body["location_fallback_used"] is True
    assert (body["lat"], body["lng"]) == CITY_CENTROIDS["Bengaluru"]
    assert any("cannot guarantee safety" in w.lower() and "sesame" in w.lower() for w in body["warnings"])
    assert any("far from bengaluru" in w.lower() for w in body["warnings"])

    # 2. In-city coordinates (within 50 km of Bengaluru centroid) are preserved
    upd_near = client.put(
        "/api/profile",
        json={"city": "Bengaluru", "lat": 12.9716, "lng": 77.5946},
        headers=auth_headers(token),
    )
    assert upd_near.status_code == 200
    assert upd_near.json()["location_fallback_used"] is False
    assert upd_near.json()["lat"] == pytest.approx(12.9716)
    assert upd_near.json()["lng"] == pytest.approx(77.5946)


def test_disliked_foods_hides_blocks_and_rechecks_cart_and_invalidates_confirmation(
    client: TestClient, db_session: Session
) -> None:
    token = _signup_user(client, "pref2@example.com", city="Bengaluru")

    # Find an open Bengaluru veg paneer dish with no allergens
    paneer_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(
            Restaurant.is_open.is_(True),
            Restaurant.city == "Bengaluru",
            Dish.veg_type == "veg",
            Dish.name.ilike("%paneer%"),
        )
    )
    assert paneer_dish is not None

    # Add paneer dish to cart and generate a preview confirmation + pending chat confirmation
    r_add = client.post(
        "/api/cart/items",
        json={"dish_id": paneer_dish.id, "quantity": 1},
        headers=auth_headers(token),
    )
    assert r_add.status_code == 200
    prev = client.post("/api/orders/preview", json={}, headers=auth_headers(token))
    assert prev.status_code == 200
    conf_id = prev.json()["confirmation_id"]

    sess_id = uuid.UUID(
        client.post("/api/chat/sessions", json={}, headers=auth_headers(token)).json()["id"]
    )
    cs_row = db_session.get(ChatSession, sess_id)
    assert cs_row is not None
    cs_row.pending_confirmation_id = conf_id
    cs_row.pending_confirmation_step = 1
    db_session.commit()

    # Now update preferences to add "paneer" to Don't recommend
    upd = client.put(
        "/api/profile",
        json={"disliked_foods": ["paneer"]},
        headers=auth_headers(token),
    )
    assert upd.status_code == 200, upd.text
    body = upd.json()
    assert paneer_dish.name in body["removed_cart_items"]
    assert body["cart"]["items"] == []
    assert any("removed" in w.lower() for w in body["warnings"])

    # Pending chat confirmation MUST be cleared
    db_session.expire_all()
    cs_after = db_session.get(ChatSession, sess_id)
    assert cs_after is not None
    assert cs_after.pending_confirmation_id is None
    assert cs_after.pending_confirmation_step == 0

    # Old confirmation_id MUST fail on place_order
    stale_place = client.post(
        "/api/orders", json={"confirmation_id": conf_id}, headers=auth_headers(token)
    )
    assert stale_place.status_code in (400, 409, 422)

    # Search hides paneer dishes; menu marks them unsafe & hides with safe_only=True
    sr = client.get(
        "/api/restaurants", params={"query": "paneer"}, headers=auth_headers(token)
    ).json()
    assert sr["count"] == 0

    menu_safe = client.get(
        f"/api/restaurants/{paneer_dish.restaurant_id}/menu",
        params={"safe_only": True},
        headers=auth_headers(token),
    ).json()
    assert all("paneer" not in d["name"].lower() for d in menu_safe["dishes"])

    # Re-adding paneer dish via REST is blocked
    r_blocked = client.post(
        "/api/cart/items",
        json={"dish_id": paneer_dish.id, "quantity": 1},
        headers=auth_headers(token),
    )
    assert r_blocked.status_code == 422
    assert r_blocked.json()["error_code"] == "DISLIKED_FOOD_BLOCKED"


def test_changing_city_rechecks_and_clears_out_of_city_cart(client: TestClient) -> None:
    token = _signup_user(client, "pref3@example.com", city="Bengaluru")
    assert (
        client.post(
            "/api/cart/items",
            json={"dish_id": "D0001", "quantity": 1},
            headers=auth_headers(token),
        ).status_code
        == 200
    )

    upd = client.put(
        "/api/profile",
        json={"city": "Mumbai"},
        headers=auth_headers(token),
    )
    assert upd.status_code == 200
    assert upd.json()["cart"]["items"] == []
    assert len(upd.json()["removed_cart_items"]) == 1
    assert any("outside your selected city" in w.lower() for w in upd.json()["warnings"])


@pytest.mark.asyncio
async def test_disliked_foods_enforced_over_mcp_and_tool_names_unchanged(
    live_server_url: str, db_session: Session  # noqa: F811
) -> None:
    paneer_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(
            Restaurant.is_open.is_(True),
            Restaurant.city == "Bengaluru",
            Dish.veg_type == "veg",
            Dish.name.ilike("%paneer%"),
        )
    )
    assert paneer_dish is not None

    async with httpx.AsyncClient() as http:
        # Verify POST /api/eval/token contract untouched
        eval_resp = await http.post(
            f"{live_server_url}/api/eval/token",
            json={"diet": "veg", "allergens": [], "city": "Bengaluru"},
        )
        assert eval_resp.status_code == 200
        assert list(eval_resp.json().keys()) == ["token"]
        token = eval_resp.json()["token"]

        # Save disliked_foods via profile API
        upd = await http.put(
            f"{live_server_url}/api/profile",
            json={"disliked_foods": ["paneer"]},
            headers={"Authorization": f"Bearer {token}"},
        )
        assert upd.status_code == 200

    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {token}"}) as mcp_http,
        streamable_http_client(f"{live_server_url}/mcp", http_client=mcp_http) as (
            read_stream,
            write_stream,
        ),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()

        # Verify exact 8 MCP tool names unchanged
        tools = {t.name for t in (await session.list_tools()).tools}
        assert tools == {
            "search_restaurants",
            "get_menu",
            "add_to_cart",
            "view_cart",
            "preview_order",
            "place_order",
            "track_order",
            "cancel_order",
        }

        # search_restaurants hides paneer dishes
        sr = _extract_payload(await session.call_tool("search_restaurants", {"query": "paneer"}))
        assert sr["count"] == 0

        # add_to_cart hard-blocks paneer dish via MCP
        ac = _extract_payload(
            await session.call_tool("add_to_cart", {"dish_id": paneer_dish.id, "quantity": 1})
        )
        assert ac["ok"] is False
        assert ac["error_code"] == "DISLIKED_FOOD_BLOCKED"
