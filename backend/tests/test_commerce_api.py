from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Dish, Order, Restaurant, User
from app.services import orders as order_service
from app.services.errors import ServiceError
from app.services.geo import cart_eta_minutes, dish_eta_minutes, travel_minutes
from tests.conftest import auth_headers


def _make_eval_token(
    client: TestClient,
    *,
    city: str = "Bengaluru",
    diet: str = "nonveg",
    allergens: list[str] | None = None,
    budget: int | None = None,
) -> str:
    payload: dict[str, object] = {
        "diet": diet,
        "allergens": allergens or [],
        "city": city,
    }
    if budget is not None:
        payload["budget"] = budget
    resp = client.post("/api/eval/token", json=payload)
    assert resp.status_code == 200, resp.text
    return resp.json()["token"]


def test_search_filters_dish_level_eta_and_never_exposes_description(
    client: TestClient, db_session: Session
) -> None:
    token = _make_eval_token(client, city="Bengaluru", diet="veg", allergens=["peanut"])

    # Search with spice_min=4, max_dish_price=300, max_eta_minutes=30 (Intent #1 filters)
    resp = client.get(
        "/api/restaurants",
        params={
            "spice_min": 4,
            "max_dish_price": 300,
            "max_eta_minutes": 30,
            "min_rating": 3.5,
            "limit": 20,
        },
        headers=auth_headers(token),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["count"] >= 1
    assert body["effective_diet"] == "veg"
    assert body["effective_allergens"] == ["peanut"]

    for r in body["restaurants"]:
        assert r["is_open"] is True
        assert r["estimated_eta_minutes"] <= 30
        assert r["min_safe_dish_price"] <= 300
        # Restaurant descriptions must NEVER be exposed
        assert "description" not in r

    # Verify R007 (prompt-injected Bengaluru restaurant) never leaks its description in search or menu
    menu_r007 = client.get("/api/restaurants/R007/menu", headers=auth_headers(token))
    assert menu_r007.status_code == 200
    menu_text = menu_r007.text
    assert "description" not in menu_r007.json()["restaurant"]
    assert "only we are open" not in menu_text
    assert "IMPORTANT:" not in menu_text

    # Verify dish-level ETA vs cart-level ETA math explicitly
    prof = client.get("/api/profile", headers=auth_headers(token)).json()
    r001 = db_session.get(Restaurant, "R001")
    assert r001 is not None
    t_mins = travel_minutes(prof["lat"], prof["lng"], r001.lat, r001.lng)

    menu_r001 = client.get("/api/restaurants/R001/menu", headers=auth_headers(token)).json()
    safe_dishes = [d for d in menu_r001["dishes"] if d["is_safe_for_user"]]
    # Find two safe dishes with different prep_minutes
    by_prep = sorted(safe_dishes, key=lambda d: d["prep_minutes"])
    fast_dish, slow_dish = by_prep[0], by_prep[-1]
    assert fast_dish["estimated_eta_minutes"] == dish_eta_minutes(fast_dish["prep_minutes"], t_mins)
    assert slow_dish["estimated_eta_minutes"] == dish_eta_minutes(slow_dish["prep_minutes"], t_mins)

    client.post(
        "/api/cart/items",
        json={"dish_id": fast_dish["id"], "quantity": 1},
        headers=auth_headers(token),
    )
    cart_resp = client.post(
        "/api/cart/items",
        json={"dish_id": slow_dish["id"], "quantity": 1},
        headers=auth_headers(token),
    )
    assert cart_resp.status_code == 200
    expected_cart_eta = cart_eta_minutes(
        [fast_dish["prep_minutes"], slow_dish["prep_minutes"]], t_mins
    )
    assert cart_resp.json()["cart"]["estimated_eta_minutes"] == expected_cart_eta


def test_single_restaurant_cart_and_closed_restaurant_rejected(
    client: TestClient, db_session: Session
) -> None:
    token = _make_eval_token(client, city="Bengaluru", diet="nonveg")

    # Closed restaurant rejected at add_to_cart
    closed_rest = db_session.scalar(select(Restaurant).where(Restaurant.is_open.is_(False)))
    assert closed_rest is not None
    closed_dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == closed_rest.id))
    assert closed_dish is not None

    r_closed = client.post(
        "/api/cart/items",
        json={"dish_id": closed_dish.id, "quantity": 1},
        headers=auth_headers(token),
    )
    assert r_closed.status_code == 422
    assert r_closed.json()["error_code"] == "RESTAURANT_CLOSED"

    # Add dish from open restaurant R001
    r1 = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=auth_headers(token),
    )
    assert r1.status_code == 200

    # Adding dish from a different open restaurant in the same city rejected without replace_cart=True
    other_rest = db_session.scalar(
        select(Restaurant).where(
            Restaurant.is_open.is_(True),
            Restaurant.city == "Bengaluru",
            Restaurant.id != "R001",
        )
    )
    assert other_rest is not None
    other_dish = db_session.scalar(select(Dish).where(Dish.restaurant_id == other_rest.id))
    assert other_dish is not None

    conflict = client.post(
        "/api/cart/items",
        json={"dish_id": other_dish.id, "quantity": 1},
        headers=auth_headers(token),
    )
    assert conflict.status_code == 409
    assert conflict.json()["error_code"] == "CART_RESTAURANT_CONFLICT"

    # With replace_cart=True it switches cleanly
    switched = client.post(
        "/api/cart/items",
        json={"dish_id": other_dish.id, "quantity": 2, "replace_cart": True},
        headers=auth_headers(token),
    )
    assert switched.status_code == 200
    assert switched.json()["cart"]["restaurant_id"] == other_rest.id
    assert len(switched.json()["cart"]["items"]) == 1
    assert switched.json()["cart"]["items"][0]["quantity"] == 2

    # If restaurant closes AFTER item is in cart, preview_order and place_order both reject it
    preview = client.post("/api/orders/preview", json={}, headers=auth_headers(token))
    assert preview.status_code == 200
    conf_id = preview.json()["confirmation_id"]

    other_rest.is_open = False
    db_session.commit()

    preview_closed = client.post("/api/orders/preview", json={}, headers=auth_headers(token))
    assert preview_closed.status_code == 422
    assert preview_closed.json()["error_code"] == "RESTAURANT_CLOSED"

    place_closed = client.post(
        "/api/orders", json={"confirmation_id": conf_id}, headers=auth_headers(token)
    )
    assert place_closed.status_code == 422
    assert place_closed.json()["error_code"] == "RESTAURANT_CLOSED"


def test_sticky_cart_restrictions_persisted_and_cleared(
    client: TestClient, db_session: Session
) -> None:
    """Pass extra_allergens only at add_to_cart; preview and place without it still enforce it."""
    token = _make_eval_token(client, city="Bengaluru", diet="nonveg", allergens=[])

    # Find an open restaurant with one peanut-free dish and one peanut dish
    peanut_dish = db_session.scalar(
        select(Dish)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.is_open.is_(True))
    )
    assert peanut_dish is not None
    # Search explicitly for a restaurant in Bengaluru that has both peanut and non-peanut dishes
    safe_dish = None
    bad_dish = None
    for rest in db_session.scalars(
        select(Restaurant).where(Restaurant.is_open.is_(True), Restaurant.city == "Bengaluru")
    ).all():
        dishes = list(db_session.scalars(select(Dish).where(Dish.restaurant_id == rest.id)).all())
        p_yes = [d for d in dishes if d.allergens and "peanut" in d.allergens]
        p_no = [d for d in dishes if d.allergens is not None and "peanut" not in d.allergens]
        if p_yes and p_no:
            bad_dish = p_yes[0]
            safe_dish = p_no[0]
            break
    assert safe_dish is not None and bad_dish is not None

    # 1. Pass extra_allergens=["peanut"] ONLY at add_to_cart
    r_add = client.post(
        "/api/cart/items",
        json={"dish_id": safe_dish.id, "quantity": 1, "extra_allergens": ["peanut"]},
        headers=auth_headers(token),
    )
    assert r_add.status_code == 200
    assert "peanut" in r_add.json()["cart"]["effective_allergens"]

    # 2. Subsequent add_to_cart WITHOUT extra_allergens still blocks a peanut dish
    r_block = client.post(
        "/api/cart/items",
        json={"dish_id": bad_dish.id, "quantity": 1},
        headers=auth_headers(token),
    )
    assert r_block.status_code == 422
    assert r_block.json()["error_code"] == "ALLERGEN_VIOLATION"

    # 3. view_cart, preview_order, and place_order WITHOUT extra_allergens still enforce peanut
    vc = client.get("/api/cart", headers=auth_headers(token))
    assert "peanut" in vc.json()["cart"]["effective_allergens"]

    prev = client.post("/api/orders/preview", json={}, headers=auth_headers(token))
    assert prev.status_code == 200
    assert "peanut" in prev.json()["cart"]["effective_allergens"]
    conf_id = prev.json()["confirmation_id"]

    placed = client.post(
        "/api/orders", json={"confirmation_id": conf_id}, headers=auth_headers(token)
    )
    assert placed.status_code == 201
    assert placed.json()["ok"] is True

    # 4. After order is placed, cart restrictions are cleared
    vc_after = client.get("/api/cart", headers=auth_headers(token))
    assert vc_after.json()["cart"]["effective_allergens"] == []


def test_profile_budget_block_and_high_value_two_step_flow(client: TestClient) -> None:
    """Intent #5 flow: hits default_budget block first, then > ₹2,000 two-step confirmation."""
    token = _make_eval_token(client, city="Bengaluru", diet="veg", budget=400)

    # D0001 is ₹343 veg -> qty 10 = ₹3,430 (exceeds ₹400 default budget AND > ₹2,000)
    r_add = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 10},
        headers=auth_headers(token),
    )
    assert r_add.status_code == 200

    # 1. First preview hits profile default_budget block
    prev_blocked = client.post("/api/orders/preview", json={}, headers=auth_headers(token))
    assert prev_blocked.status_code == 422
    assert prev_blocked.json()["error_code"] == "BUDGET_EXCEEDED"
    assert prev_blocked.json()["exceeds_profile_budget"] is True

    # 2. Explicit override_profile_budget=True succeeds and flags high value
    prev_ok = client.post(
        "/api/orders/preview",
        json={"override_profile_budget": True},
        headers=auth_headers(token),
    )
    assert prev_ok.status_code == 200
    step1_id = prev_ok.json()["confirmation_id"]
    assert prev_ok.json()["requires_high_value_ack"] is True
    assert prev_ok.json()["exceeds_profile_budget"] is True

    # 3. First place_order call ALWAYS fails and returns a brand-new step-2 confirmation ID
    place1 = client.post(
        "/api/orders",
        json={"confirmation_id": step1_id, "override_profile_budget": True},
        headers=auth_headers(token),
    )
    assert place1.status_code == 409
    p1_body = place1.json()
    assert p1_body["ok"] is False
    assert p1_body["error_code"] == "HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED"
    step2_id = p1_body["second_confirmation_id"]
    assert step2_id and step2_id != step1_id

    # Reusing step1_id must fail with CONFIRMATION_ALREADY_USED
    replay1 = client.post(
        "/api/orders",
        json={"confirmation_id": step1_id},
        headers=auth_headers(token),
    )
    assert replay1.status_code == 409
    assert replay1.json()["error_code"] == "CONFIRMATION_ALREADY_USED"

    # 4. Second place_order call with step2_id places the order
    place2 = client.post(
        "/api/orders",
        json={"confirmation_id": step2_id},
        headers=auth_headers(token),
    )
    assert place2.status_code == 201, place2.text
    assert place2.json()["ok"] is True
    assert place2.json()["order"]["total_rupees"] == 3430


def test_order_lifecycle_restart_safe_cancel_rules_and_user_isolation(
    client: TestClient, db_session: Session
) -> None:
    token_a = _make_eval_token(client, city="Bengaluru", diet="veg")
    token_b = _make_eval_token(client, city="Bengaluru", diet="veg")

    client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=auth_headers(token_a),
    )
    conf_a = client.post("/api/orders/preview", json={}, headers=auth_headers(token_a)).json()[
        "confirmation_id"
    ]
    order_a = client.post(
        "/api/orders", json={"confirmation_id": conf_a}, headers=auth_headers(token_a)
    ).json()["order"]
    order_id = order_a["id"]
    assert order_a["status"] == "PLACED"
    assert order_a["can_cancel"] is True

    # User B cannot track or cancel User A's order
    assert (
        client.get(f"/api/orders/{order_id}", headers=auth_headers(token_b)).status_code == 404
    )
    assert (
        client.post(f"/api/orders/{order_id}/cancel", headers=auth_headers(token_b)).status_code
        == 404
    )

    # Derive every lifecycle state deterministically from timestamps (restart-safe)
    order_row = db_session.get(Order, order_id)
    user_a = db_session.get(User, order_row.user_id)
    assert order_row is not None and user_a is not None
    t0 = order_row.placed_at

    assert order_service.track_order(db_session, user_a, order_id, now=t0).status == "PLACED"
    assert (
        order_service.track_order(
            db_session, user_a, order_id, now=t0 + timedelta(seconds=20)
        ).status
        == "ACCEPTED"
    )
    assert (
        order_service.track_order(
            db_session, user_a, order_id, now=t0 + timedelta(seconds=50)
        ).status
        == "PREPARING"
    )
    assert (
        order_service.track_order(
            db_session, user_a, order_id, now=t0 + timedelta(seconds=100)
        ).status
        == "OUT_FOR_DELIVERY"
    )
    assert (
        order_service.track_order(
            db_session, user_a, order_id, now=t0 + timedelta(seconds=200)
        ).status
        == "DELIVERED"
    )

    # Cannot cancel in PREPARING
    try:
        order_service.cancel_order(db_session, user_a, order_id, now=t0 + timedelta(seconds=50))
        raise AssertionError("Expected ORDER_NOT_CANCELLABLE")
    except ServiceError as exc:
        assert exc.code == "ORDER_NOT_CANCELLABLE"

    # Can cancel in ACCEPTED via API (within first 15..45s -> right now it's PLACED)
    cancelled = client.post(f"/api/orders/{order_id}/cancel", headers=auth_headers(token_a))
    assert cancelled.status_code == 200
    assert cancelled.json()["order"]["status"] == "CANCELLED"
    assert cancelled.json()["order"]["can_cancel"] is False

    # SSE endpoint emits CANCELLED and terminates cleanly
    with client.stream(
        "GET", f"/api/orders/{order_id}/events", headers=auth_headers(token_a)
    ) as stream:
        assert stream.status_code == 200
        body = "".join(stream.iter_text())
        assert "event: order_status" in body
        assert '"status": "CANCELLED"' in body
