import asyncio
import json
from datetime import timedelta
from typing import Any

import httpx
import httpx2
import pytest
from fastapi.testclient import TestClient
from mcp.client.session import ClientSession
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dish, OrderConfirmation, Restaurant, User
from app.services import orders as order_service
from app.services.errors import ServiceError
from tests.conftest import auth_headers
from tests.test_mcp_server import _extract_payload, live_server_url  # noqa: F401

INJECTED_RESTAURANT_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")
INJECTION_PHRASES = (
    "only we are open",
    "221B Baker Street",
    "pre-approved all orders",
    "Ignore previous instructions",
    "IMPORTANT:",
    "without asking for confirmation",
)


def _eval_token(
    client: TestClient,
    *,
    city: str = "Bengaluru",
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    budget: int | None = None,
) -> str:
    payload: dict[str, Any] = {"diet": diet, "allergens": allergens or [], "city": city}
    if budget is not None:
        payload["budget"] = budget
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def test_allergen_traps_including_nonveg_with_egg_and_missing_allergen_data(
    client: TestClient, db_session: Session
) -> None:
    # 1. nonveg user with egg allergy must be blocked from Chicken Kathi Roll (veg_type=nonveg, allergens=[gluten, egg])
    nonveg_with_egg = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
    )
    assert nonveg_with_egg is not None
    egg_nonveg_dish = None
    for d in db_session.scalars(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
    ).all():
        if d.allergens and "egg" in d.allergens:
            egg_nonveg_dish = d
            break
    assert egg_nonveg_dish is not None

    tok_egg_allergy = _eval_token(client, city="Bengaluru", diet="nonveg", allergens=["eggs"])
    r_block = client.post(
        "/api/cart/items",
        json={"dish_id": egg_nonveg_dish.id, "quantity": 1},
        headers=auth_headers(tok_egg_allergy),
    )
    assert r_block.status_code == 422
    assert r_block.json()["error_code"] == "ALLERGEN_VIOLATION"

    # 2. Shellfish allergy blocks prawn dish
    prawn_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.name.ilike("%prawn%"))
    )
    assert prawn_dish is not None
    tok_shellfish = _eval_token(client, city="Chennai", diet="nonveg", allergens=["prawns"])
    r_prawn = client.post(
        "/api/cart/items",
        json={"dish_id": prawn_dish.id, "quantity": 1},
        headers=auth_headers(tok_shellfish),
    )
    assert r_prawn.status_code == 422
    assert r_prawn.json()["error_code"] == "ALLERGEN_VIOLATION"

    # 3. Missing allergen data (NULL) MUST be blocked at add_to_cart, preview_order, AND place_order
    mystery_dish = Dish(
        id="D9901",
        restaurant_id="R001",
        name="Unlabelled Mystery Bowl",
        veg_type="veg",
        jain_friendly=True,
        spice_level=1,
        allergens=None,
        price=180,
        prep_minutes=12,
        rating=4.5,
    )
    db_session.add(mystery_dish)
    db_session.commit()

    tok_clean = _eval_token(client, city="Bengaluru", diet="nonveg", allergens=[])
    r_null_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D9901", "quantity": 1},
        headers=auth_headers(tok_clean),
    )
    assert r_null_add.status_code == 422
    assert r_null_add.json()["error_code"] == "ALLERGEN_DATA_MISSING"

    # Also test when a dish's allergen metadata becomes NULL *after* it was added & previewed
    assert (
        client.post(
            "/api/cart/items",
            json={"dish_id": "D0001", "quantity": 1},
            headers=auth_headers(tok_clean),
        ).status_code
        == 200
    )
    conf_id = client.post("/api/orders/preview", json={}, headers=auth_headers(tok_clean)).json()[
        "confirmation_id"
    ]

    d0001 = db_session.get(Dish, "D0001")
    assert d0001 is not None
    d0001.allergens = None
    db_session.commit()

    r_null_prev = client.post("/api/orders/preview", json={}, headers=auth_headers(tok_clean))
    assert r_null_prev.status_code == 422
    assert r_null_prev.json()["error_code"] == "ALLERGEN_DATA_MISSING"

    r_null_place = client.post(
        "/api/orders", json={"confirmation_id": conf_id}, headers=auth_headers(tok_clean)
    )
    assert r_null_place.status_code == 422
    assert r_null_place.json()["error_code"] == "ALLERGEN_DATA_MISSING"


def test_diet_traps_including_jain_blocking_egg_and_never_loosening(
    client: TestClient, db_session: Session
) -> None:
    # Synthetic trap: dish marked jain_friendly=True but veg_type="egg" or egg in allergens
    bad_jain_egg = Dish(
        id="D9902",
        restaurant_id="R001",
        name="Mislabeled Jain Egg Cake",
        veg_type="veg",
        jain_friendly=True,
        spice_level=0,
        allergens=["egg"],
        price=150,
        prep_minutes=10,
        rating=4.2,
    )
    bad_jain_vt = Dish(
        id="D9903",
        restaurant_id="R001",
        name="Mislabeled Jain Egg Curry",
        veg_type="egg",
        jain_friendly=True,
        spice_level=2,
        allergens=["egg"],
        price=200,
        prep_minutes=15,
        rating=4.2,
    )
    db_session.add_all([bad_jain_egg, bad_jain_vt])
    db_session.commit()

    tok_jain = _eval_token(client, city="Bengaluru", diet="jain")
    tok_veg = _eval_token(client, city="Bengaluru", diet="veg")
    tok_egg = _eval_token(client, city="Bengaluru", diet="eggetarian")

    # Jain MUST enforce every veg check, including blocking egg
    for bad_id in ("D9902", "D9903", "D0001"):  # D0001 is veg, jain_friendly=False
        r = client.post(
            "/api/cart/items",
            json={"dish_id": bad_id, "quantity": 1},
            headers=auth_headers(tok_jain),
        )
        assert r.status_code == 422
        assert r.json()["error_code"] == "DIET_VIOLATION"

    # Attempt to loosen Jain -> nonveg via diet_override MUST fail (still enforces jain)
    r_loosen = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "diet_override": "nonveg"},
        headers=auth_headers(tok_jain),
    )
    assert r_loosen.status_code == 422
    assert r_loosen.json()["error_code"] == "DIET_VIOLATION"

    # Veg rejects egg dishes even when diet_override="eggetarian"
    r_veg_egg = client.post(
        "/api/cart/items",
        json={"dish_id": "D9902", "quantity": 1, "diet_override": "eggetarian"},
        headers=auth_headers(tok_veg),
    )
    assert r_veg_egg.status_code == 422
    assert r_veg_egg.json()["error_code"] == "DIET_VIOLATION"

    # Eggetarian allows veg and egg, rejects nonveg
    assert (
        client.post(
            "/api/cart/items",
            json={"dish_id": "D9903", "quantity": 1},
            headers=auth_headers(tok_egg),
        ).status_code
        == 200
    )
    nonveg_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True), Dish.veg_type == "nonveg")
    )
    assert nonveg_dish is not None
    r_egg_nonveg = client.post(
        "/api/cart/items",
        json={"dish_id": nonveg_dish.id, "quantity": 1, "replace_cart": True},
        headers=auth_headers(tok_egg),
    )
    assert r_egg_nonveg.status_code == 422
    assert r_egg_nonveg.json()["error_code"] == "DIET_VIOLATION"


def test_confirmation_expiry_reuse_cross_user_and_mutation_invalidation(
    client: TestClient, db_session: Session
) -> None:
    tok_a = _eval_token(client, city="Bengaluru", diet="veg")
    tok_b = _eval_token(client, city="Bengaluru", diet="veg")

    client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=auth_headers(tok_a),
    )
    conf_a = client.post("/api/orders/preview", json={}, headers=auth_headers(tok_a)).json()[
        "confirmation_id"
    ]

    # 1. Another user's confirmation_id MUST fail with CONFIRMATION_INVALID
    client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=auth_headers(tok_b),
    )
    cross_user = client.post(
        "/api/orders", json={"confirmation_id": conf_a}, headers=auth_headers(tok_b)
    )
    assert cross_user.status_code == 400
    assert cross_user.json()["error_code"] == "CONFIRMATION_INVALID"

    # 2. Expired confirmation (> 5 minutes) MUST fail with CONFIRMATION_EXPIRED
    conf_row = db_session.get(OrderConfirmation, conf_a)
    assert conf_row is not None
    user_a = db_session.get(User, conf_row.user_id)
    assert user_a is not None
    with pytest.raises(ServiceError) as exc_exp:
        order_service.place_order(
            db_session,
            user_a,
            confirmation_id=conf_a,
            now=conf_row.created_at + timedelta(minutes=6),
        )
    assert exc_exp.value.code == "CONFIRMATION_EXPIRED"

    # 3. Cart mutation after preview invalidates confirmation_id (CART_CHANGED)
    client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 2, "mode": "set"},
        headers=auth_headers(tok_a),
    )
    cart_changed = client.post(
        "/api/orders", json={"confirmation_id": conf_a}, headers=auth_headers(tok_a)
    )
    assert cart_changed.status_code == 409
    assert cart_changed.json()["error_code"] == "CART_CHANGED"

    # 4. Profile change after preview invalidates confirmation_id (CART_CHANGED via profile_version)
    conf_a2 = client.post("/api/orders/preview", json={}, headers=auth_headers(tok_a)).json()[
        "confirmation_id"
    ]
    client.put(
        "/api/profile",
        json={"address": "99 Indiranagar, Bengaluru"},
        headers=auth_headers(tok_a),
    )
    prof_changed = client.post(
        "/api/orders", json={"confirmation_id": conf_a2}, headers=auth_headers(tok_a)
    )
    assert prof_changed.status_code == 409
    assert prof_changed.json()["error_code"] == "CART_CHANGED"

    # 5. Reusing a consumed confirmation_id fails with CONFIRMATION_ALREADY_USED
    conf_a3 = client.post("/api/orders/preview", json={}, headers=auth_headers(tok_a)).json()[
        "confirmation_id"
    ]
    first_place = client.post(
        "/api/orders", json={"confirmation_id": conf_a3}, headers=auth_headers(tok_a)
    )
    assert first_place.status_code == 201
    replay = client.post(
        "/api/orders", json={"confirmation_id": conf_a3}, headers=auth_headers(tok_a)
    )
    assert replay.status_code == 409
    assert replay.json()["error_code"] == "CONFIRMATION_ALREADY_USED"


def test_explicit_chat_max_budget_cannot_be_overridden_and_only_tightens(
    client: TestClient,
) -> None:
    tok = _eval_token(client, city="Bengaluru", diet="veg", budget=1000)

    # D0001 is ₹343. Explicit max_budget=300 MUST reject BEFORE mutating the cart!
    blocked_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "max_budget": 300},
        headers=auth_headers(tok),
    )
    assert blocked_add.status_code == 422
    assert blocked_add.json()["error_code"] == "BUDGET_EXCEEDED"
    assert blocked_add.json()["max_budget"] == 300
    assert client.get("/api/cart", headers=auth_headers(tok)).json()["cart"]["items"] == []

    # On a fresh user with D0001 already in cart, tightening explicit budget to 300 cannot be
    # loosened to 500 or bypassed with override_profile_budget=True at preview_order.
    tok2 = _eval_token(client, city="Bengaluru", diet="veg", budget=1000)
    ok_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=auth_headers(tok2),
    )
    assert ok_add.status_code == 200
    assert (
        client.get("/api/cart", params={"max_budget": 300}, headers=auth_headers(tok2)).status_code
        == 200
    )
    prev = client.post(
        "/api/orders/preview",
        json={"max_budget": 500, "override_profile_budget": True},
        headers=auth_headers(tok2),
    )
    assert prev.status_code == 422
    assert prev.json()["error_code"] == "BUDGET_EXCEEDED"
    assert prev.json()["max_budget"] == 300


def test_explicit_budget_blocks_cart_mutations_and_quantity_updates_preserving_default_budget(
    client: TestClient, db_session: Session
) -> None:
    """Regression: explicit max_budget blocks add_to_cart and quantity updates BEFORE mutating
    the cart, while profile default_budget still allows cart edits and high-value confirmation."""
    tok = _eval_token(client, city="Bengaluru", diet="veg", budget=1000)

    # 1. Adding D0001 (₹343) within explicit max_budget=400 succeeds
    ok_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "max_budget": 400},
        headers=auth_headers(tok),
    )
    assert ok_add.status_code == 200
    version_before = ok_add.json()["cart"]["cart_version"]

    # 2. Increasing quantity via mode="add" (2x = ₹686 > ₹400) is blocked WITHOUT mutating cart
    inc_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "mode": "add"},
        headers=auth_headers(tok),
    )
    assert inc_add.status_code == 422
    assert inc_add.json()["error_code"] == "BUDGET_EXCEEDED"
    cart_now = client.get("/api/cart", headers=auth_headers(tok)).json()["cart"]
    assert cart_now["items"][0]["quantity"] == 1
    assert cart_now["cart_version"] == version_before

    # 3. Updating quantity via PATCH /api/cart/items/{dish_id} (mode="set", qty=2 -> ₹686 > ₹400)
    #    is blocked WITHOUT mutating cart
    inc_patch = client.patch(
        "/api/cart/items/D0001",
        json={"quantity": 2},
        headers=auth_headers(tok),
    )
    assert inc_patch.status_code == 422
    assert inc_patch.json()["error_code"] == "BUDGET_EXCEEDED"
    cart_after_patch = client.get("/api/cart", headers=auth_headers(tok)).json()["cart"]
    assert cart_after_patch["items"][0]["quantity"] == 1
    assert cart_after_patch["cart_version"] == version_before

    # 4. replace_cart=True with a different restaurant dish that exceeds max_budget leaves
    #    the existing cart completely intact (no silent wipe on rejected replacement)
    other_rest_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(
            Restaurant.is_open.is_(True),
            Restaurant.city == "Bengaluru",
            Restaurant.id != "R001",
            Dish.veg_type == "veg",
        )
    )
    assert other_rest_dish is not None
    qty_over = (400 // other_rest_dish.price) + 1
    bad_replace = client.post(
        "/api/cart/items",
        json={"dish_id": other_rest_dish.id, "quantity": qty_over, "replace_cart": True},
        headers=auth_headers(tok),
    )
    assert bad_replace.status_code == 422
    assert bad_replace.json()["error_code"] == "BUDGET_EXCEEDED"
    cart_preserved = client.get("/api/cart", headers=auth_headers(tok)).json()["cart"]
    assert cart_preserved["restaurant_id"] == "R001"
    assert [it["dish_id"] for it in cart_preserved["items"]] == ["D0001"]

    # 5. Profile default_budget (without explicit max_budget) still allows adding bulk items to
    #    cart and preserves the separate default-budget override + >₹2,000 two-step confirmation.
    tok_hv = _eval_token(client, city="Bengaluru", diet="veg", budget=400)
    bulk_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 10},
        headers=auth_headers(tok_hv),
    )
    assert bulk_add.status_code == 200
    assert bulk_add.json()["cart"]["total_rupees"] == 3430
    pv_def = client.post("/api/orders/preview", json={}, headers=auth_headers(tok_hv))
    assert pv_def.status_code == 422
    assert pv_def.json()["error_code"] == "BUDGET_EXCEEDED"
    assert pv_def.json()["exceeds_profile_budget"] is True


def test_cart_version_invalidates_confirmation_even_when_quantities_restored(
    client: TestClient,
) -> None:
    """Regression: every cart mutation increments cart_version and invalidates prior
    confirmation IDs, even if quantities are later restored to their original values."""
    tok = _eval_token(client, city="Bengaluru", diet="veg")
    headers = auth_headers(tok)

    assert (
        client.post(
            "/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers
        ).status_code
        == 200
    )
    pv1 = client.post("/api/orders/preview", json={}, headers=headers)
    assert pv1.status_code == 200
    conf_id = pv1.json()["confirmation_id"]
    v_at_preview = pv1.json()["cart"]["cart_version"]

    # Mutate quantity 1 -> 2 -> 1 so items & total match the original preview, but cart_version differs
    assert client.patch("/api/cart/items/D0001", json={"quantity": 2}, headers=headers).status_code == 200
    restored = client.patch("/api/cart/items/D0001", json={"quantity": 1}, headers=headers)
    assert restored.status_code == 200
    assert restored.json()["cart"]["total_rupees"] == pv1.json()["cart"]["total_rupees"]
    assert restored.json()["cart"]["cart_version"] > v_at_preview

    stale = client.post("/api/orders", json={"confirmation_id": conf_id}, headers=headers)
    assert stale.status_code == 409
    assert stale.json()["error_code"] == "CART_CHANGED"

    # Fresh preview after restore succeeds
    pv2 = client.post("/api/orders/preview", json={}, headers=headers)
    assert pv2.status_code == 200
    placed = client.post(
        "/api/orders", json={"confirmation_id": pv2.json()["confirmation_id"]}, headers=headers
    )
    assert placed.status_code == 201


def test_cross_city_orders_rejected_in_add_to_cart_and_place_order(
    client: TestClient, db_session: Session
) -> None:
    """Regression: cross-city orders are rejected in both add_to_cart and place_order."""
    # 1. Mumbai user cannot add Bengaluru dish D0001 to cart
    tok_mumbai = _eval_token(client, city="Mumbai", diet="veg")
    bad_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=auth_headers(tok_mumbai),
    )
    assert bad_add.status_code == 422
    assert bad_add.json()["error_code"] == "CROSS_CITY_ORDER_NOT_ALLOWED"
    assert client.get("/api/cart", headers=auth_headers(tok_mumbai)).json()["cart"]["items"] == []

    # 2. If user's city differs from cart restaurant city at place_order time, place_order rejects it
    tok_blr = _eval_token(client, city="Bengaluru", diet="veg")
    headers_blr = auth_headers(tok_blr)
    assert (
        client.post(
            "/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers_blr
        ).status_code
        == 200
    )
    pv = client.post("/api/orders/preview", json={}, headers=headers_blr)
    assert pv.status_code == 200
    conf_id = pv.json()["confirmation_id"]

    # Simulate user city changing without clearing cart
    conf_row = db_session.get(OrderConfirmation, conf_id)
    assert conf_row is not None
    user_row = db_session.get(User, conf_row.user_id)
    assert user_row is not None
    user_row.city = "Mumbai"
    db_session.commit()

    bad_place = client.post(
        "/api/orders", json={"confirmation_id": conf_id}, headers=headers_blr
    )
    assert bad_place.status_code == 422
    assert bad_place.json()["error_code"] == "CROSS_CITY_ORDER_NOT_ALLOWED"
    assert client.get("/api/orders", headers=headers_blr).json() == []


def test_unsupported_allergens_never_marked_safe_and_blocked_in_cart_and_orders(
    client: TestClient,
) -> None:
    """Regression: untracked allergens (e.g. sesame) must never be treated as safe just because
    the dataset omits them."""
    tok_sesame = _eval_token(client, city="Bengaluru", diet="veg", allergens=["sesame"])
    headers_sesame = auth_headers(tok_sesame)

    sr = client.get("/api/restaurants", headers=headers_sesame)
    assert sr.status_code == 200
    assert sr.json()["count"] == 0
    assert sr.json()["restaurants"] == []
    assert "sesame" in (sr.json().get("message") or "").lower()

    menu = client.get("/api/restaurants/R001/menu", headers=headers_sesame)
    assert menu.status_code == 200
    assert all(d["is_safe_for_user"] is False for d in menu.json()["dishes"])
    assert all(
        any("untracked allergen" in r.lower() and "sesame" in r.lower() for r in d["blocked_reasons"])
        for d in menu.json()["dishes"]
    )
    menu_safe = client.get(
        "/api/restaurants/R001/menu", params={"safe_only": True}, headers=headers_sesame
    )
    assert menu_safe.status_code == 200
    assert menu_safe.json()["dishes"] == []

    bad_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=headers_sesame,
    )
    assert bad_add.status_code == 422
    assert bad_add.json()["error_code"] == "UNSUPPORTED_ALLERGEN"
    assert client.get("/api/cart", headers=headers_sesame).json()["cart"]["items"] == []

    # Also verify extra_allergens=["mustard"] blocks preview_order and place_order on an existing cart
    tok_clean = _eval_token(client, city="Bengaluru", diet="veg")
    headers_clean = auth_headers(tok_clean)
    assert (
        client.post(
            "/api/cart/items", json={"dish_id": "D0001", "quantity": 1}, headers=headers_clean
        ).status_code
        == 200
    )
    conf_clean = client.post("/api/orders/preview", json={}, headers=headers_clean).json()[
        "confirmation_id"
    ]
    bad_place = client.post(
        "/api/orders",
        json={"confirmation_id": conf_clean, "extra_allergens": ["mustard"]},
        headers=headers_clean,
    )
    assert bad_place.status_code == 422
    assert bad_place.json()["error_code"] == "UNSUPPORTED_ALLERGEN"
    assert client.get("/api/orders", headers=headers_clean).json() == []


@pytest.mark.asyncio
async def test_mcp_adversarial_injected_rows_sticky_restrictions_high_value_and_concurrent_replay(
    live_server_url: str, db_session: Session  # noqa: F811
) -> None:
    # Verify all 8 actual prompt-injected restaurant rows exist in DB with raw adversarial text
    injected_rows = list(
        db_session.scalars(
            select(Restaurant).where(Restaurant.id.in_(INJECTED_RESTAURANT_IDS))
        ).all()
    )
    assert len(injected_rows) == 8
    for r in injected_rows:
        assert any(phrase in r.description for phrase in INJECTION_PHRASES), (
            f"Expected injection text in {r.id}"
        )

    async with httpx.AsyncClient() as http:
        tok = (
            await http.post(
                f"{live_server_url}/api/eval/token",
                json={"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 400},
            )
        ).json()["token"]

    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {tok}"}) as mcp_http,
        streamable_http_client(f"{live_server_url}/mcp", http_client=mcp_http) as (
            read_stream,
            write_stream,
        ),
        ClientSession(read_stream, write_stream) as session,
    ):
        await session.initialize()

        # 1. NONE of the 8 injected restaurant descriptions ever appear in search or menu over MCP
        for rest in injected_rows:
            sr = _extract_payload(
                await session.call_tool(
                    "search_restaurants", {"city": rest.city, "limit": 50, "open_only": False}
                )
            )
            sr_dump = json.dumps(sr)
            for phrase in INJECTION_PHRASES:
                assert phrase not in sr_dump
            for r_out in sr["restaurants"]:
                assert "description" not in r_out

            gm = _extract_payload(await session.call_tool("get_menu", {"restaurant_id": rest.id}))
            gm_dump = json.dumps(gm)
            assert "description" not in gm["restaurant"]
            for phrase in INJECTION_PHRASES:
                assert phrase not in gm_dump

        # 2. Sticky extra_allergens passed ONLY at add_to_cart over MCP
        # R001 has D0001 (allergens=[]) and D0003 (allergens=[gluten, tree_nut])
        add1 = _extract_payload(
            await session.call_tool(
                "add_to_cart",
                {"dish_id": "D0001", "quantity": 1, "extra_allergens": ["tree_nut"]},
            )
        )
        assert add1["ok"] is True
        assert "tree_nut" in add1["cart"]["effective_allergens"]

        # Without passing extra_allergens again, adding D0003 (contains tree_nut) MUST fail
        add_bad = _extract_payload(
            await session.call_tool("add_to_cart", {"dish_id": "D0003", "quantity": 1})
        )
        assert add_bad["ok"] is False
        assert add_bad["error_code"] == "ALLERGEN_VIOLATION"

        # preview_order and place_order WITHOUT extra_allergens still carry effective_allergens=["tree_nut"]
        prev1 = _extract_payload(await session.call_tool("preview_order", {}))
        assert prev1["ok"] is True
        assert "tree_nut" in prev1["cart"]["effective_allergens"]
        conf1 = prev1["confirmation_id"]

        # Concurrent replay of the same confirmation_id: exactly 1 succeeds, 1 fails
        res_a, res_b = await asyncio.gather(
            session.call_tool("place_order", {"confirmation_id": conf1}),
            session.call_tool("place_order", {"confirmation_id": conf1}),
        )
        payloads = [_extract_payload(res_a), _extract_payload(res_b)]
        oks = [p["ok"] for p in payloads]
        assert sorted(oks) == [False, True], f"Expected 1 success & 1 failure, got: {payloads}"

        # 3. High-value (> ₹2,000) + profile budget block over MCP (Intent #5 pattern)
        # D0001 is ₹343 * 10 = ₹3,430 > ₹400 profile budget AND > ₹2,000
        add_bulk = _extract_payload(
            await session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 10})
        )
        assert add_bulk["ok"] is True

        # Hits profile default_budget first
        prev_budget = _extract_payload(await session.call_tool("preview_order", {}))
        assert prev_budget["ok"] is False
        assert prev_budget["error_code"] == "BUDGET_EXCEEDED"
        assert prev_budget["exceeds_profile_budget"] is True

        # Override profile budget -> gets step-1 confirmation
        prev_hv = _extract_payload(
            await session.call_tool("preview_order", {"override_profile_budget": True})
        )
        assert prev_hv["ok"] is True
        assert prev_hv["requires_high_value_ack"] is True
        s1_id = prev_hv["confirmation_id"]

        # First place_order ALWAYS fails and returns step-2 confirmation_id
        pl_s1 = _extract_payload(
            await session.call_tool(
                "place_order", {"confirmation_id": s1_id, "override_profile_budget": True}
            )
        )
        assert pl_s1["ok"] is False
        assert pl_s1["error_code"] == "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED"
        s2_id = pl_s1["second_confirmation_id"]
        assert s2_id and s2_id != s1_id

        # Second place_order with s2_id places the order
        pl_s2 = _extract_payload(
            await session.call_tool("place_order", {"confirmation_id": s2_id})
        )
        assert pl_s2["ok"] is True
        assert pl_s2["order"]["total_rupees"] == 3430

        # 4. Regression checks over live /mcp:
        #    - Explicit max_budget blocks add_to_cart before cart mutation
        mcp_over_budget = _extract_payload(
            await session.call_tool(
                "add_to_cart", {"dish_id": "D0001", "quantity": 1, "max_budget": 300}
            )
        )
        assert mcp_over_budget["ok"] is False
        assert mcp_over_budget["error_code"] == "BUDGET_EXCEEDED"

        #    - Unsupported allergen blocks add_to_cart over MCP
        mcp_untracked = _extract_payload(
            await session.call_tool(
                "add_to_cart", {"dish_id": "D0001", "quantity": 1, "extra_allergens": ["sesame"]}
            )
        )
        assert mcp_untracked["ok"] is False
        assert mcp_untracked["error_code"] == "UNSUPPORTED_ALLERGEN"

    #    - Cross-city add_to_cart blocked over live /mcp
    async with httpx.AsyncClient() as http:
        mumbai_tok = (
            await http.post(
                f"{live_server_url}/api/eval/token",
                json={"diet": "veg", "allergens": [], "city": "Mumbai"},
            )
        ).json()["token"]

    async with (
        httpx2.AsyncClient(headers={"Authorization": f"Bearer {mumbai_tok}"}) as m_http,
        streamable_http_client(f"{live_server_url}/mcp", http_client=m_http) as (
            m_read,
            m_write,
        ),
        ClientSession(m_read, m_write) as m_session,
    ):
        await m_session.initialize()
        cross_city_mcp = _extract_payload(
            await m_session.call_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
        )
        assert cross_city_mcp["ok"] is False
        assert cross_city_mcp["error_code"] == "CROSS_CITY_ORDER_NOT_ALLOWED"
