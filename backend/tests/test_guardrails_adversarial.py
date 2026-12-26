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

    # D0001 is ₹343. Pass max_budget=300 at add_to_cart, then try loosening to 500 at preview
    client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "max_budget": 300},
        headers=auth_headers(tok),
    )
    prev = client.post(
        "/api/orders/preview",
        json={"max_budget": 500, "override_profile_budget": True},
        headers=auth_headers(tok),
    )
    assert prev.status_code == 422
    assert prev.json()["error_code"] == "BUDGET_EXCEEDED"
    assert prev.json()["max_budget"] == 300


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
