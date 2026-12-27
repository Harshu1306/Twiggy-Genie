from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agent.genie import _build_suggestions_reply_from_menus, _compact_tool_result_for_llm
from app.models import Dish, Restaurant
from app.services.meals import (
    classify_cuisine_meal_category,
    classify_dish_meal_category,
    detect_requested_meal_category,
    extract_requested_dish_keyword,
)
from tests.conftest import auth_headers


def test_meal_category_classifier_and_request_detection() -> None:
    # Snacks (Street Food & chaat/vada items)
    for dish_name, cuisine in [
        ("Dabeli", "Street Food"),
        ("Vada Pav (Regular)", "Street Food"),
        ("Bhel Puri (Combo)", "Street Food"),
        ("Pani Puri (Large)", "Street Food"),
        ("Pav Bhaji", "Street Food"),
        ("Chicken Kathi Roll (Large)", "Street Food"),
        ("Sprouts Chaat", "Healthy"),
        ("Medu Vada", "South Indian"),
    ]:
        assert classify_dish_meal_category(dish_name, cuisine) == "snack", dish_name

    # Main meals
    for dish_name, cuisine in [
        ("Paneer Biryani (Large)", "Biryani"),
        ("Veg Thali (Coastal)", "Seafood"),
        ("Mysore Masala Dosa", "South Indian"),
        ("Idli Sambar", "South Indian"),
        ("Kadai Paneer", "North Indian"),
        ("Dal Makhani", "North Indian"),
        ("Jeera Rice", "North Indian"),
        ("Aloo Paratha", "North Indian"),
        ("Schezwan Fried Rice", "Chinese"),
        ("Millet Khichdi", "Healthy"),
    ]:
        assert classify_dish_meal_category(dish_name, cuisine) == "main_meal", dish_name

    # Desserts
    for dish_name, cuisine in [
        ("Gulab Jamun (Regular)", "Desserts"),
        ("Rasmalai", "Desserts"),
        ("Chocolate Brownie", "Desserts"),
        ("Fruit Custard", "Desserts"),
        ("Peanut Chikki", "Desserts"),
    ]:
        assert classify_dish_meal_category(dish_name, cuisine) == "dessert", dish_name

    assert classify_cuisine_meal_category("Street Food") == "snack"
    assert classify_cuisine_meal_category("Desserts") == "dessert"
    assert classify_cuisine_meal_category("North Indian") == "main_meal"

    assert detect_requested_meal_category("Get me a light Jain lunch") == "main_meal"
    assert detect_requested_meal_category("Something filling for dinner") == "main_meal"
    assert detect_requested_meal_category("Order some street food snacks") == "snack"
    assert detect_requested_meal_category("A dessert under 150") == "dessert"
    assert detect_requested_meal_category("yes") is None


def test_lunch_prioritizes_main_meals_and_falls_back_to_snacks_only_when_none_fit() -> None:
    # 1. Search results: even when Street Food has a higher rating, lunch filters to main-meal
    #    restaurants first when any main-meal restaurant exists.
    search_payload = {
        "ok": True,
        "count": 3,
        "effective_diet": "veg",
        "effective_allergens": [],
        "restaurants": [
            {
                "id": "R005",
                "name": "Tadka Junction 5",
                "cuisine": "Street Food",
                "rating": 4.9,
                "estimated_eta_minutes": 18,
                "min_safe_dish_price": 114,
                "matching_dish_count": 5,
            },
            {
                "id": "R025",
                "name": "Dosa Co 25",
                "cuisine": "North Indian",
                "rating": 3.8,
                "estimated_eta_minutes": 24,
                "min_safe_dish_price": 272,
                "matching_dish_count": 4,
            },
            {
                "id": "R001",
                "name": "Chaat Hub 1",
                "cuisine": "South Indian",
                "rating": 4.7,
                "estimated_eta_minutes": 22,
                "min_safe_dish_price": 286,
                "matching_dish_count": 6,
            },
        ],
    }
    compact_lunch_search = _compact_tool_result_for_llm(
        "search_restaurants", search_payload, preferred_meal="main_meal"
    )
    rest_ids = [r["id"] for r in compact_lunch_search["restaurants"]]
    assert "R005" not in rest_ids
    assert rest_ids == ["R025", "R001"]

    # When ONLY snack restaurants exist, keep them with a clear note
    only_snacks_search = {
        **search_payload,
        "count": 1,
        "restaurants": [search_payload["restaurants"][0]],
    }
    compact_fallback_search = _compact_tool_result_for_llm(
        "search_restaurants", only_snacks_search, preferred_meal="main_meal"
    )
    assert [r["id"] for r in compact_fallback_search["restaurants"]] == ["R005"]
    assert "no main meal" in compact_fallback_search.get("note", "").lower()

    # 2. Menu results: for lunch, prioritize safe main meals over snacks (like Medu Vada)
    menu_payload = {
        "ok": True,
        "restaurant": {
            "id": "R001",
            "name": "Chaat Hub 1",
            "cuisine": "South Indian",
            "rating": 4.7,
            "is_open": True,
        },
        "dishes": [
            {
                "id": "D0007",
                "name": "Medu Vada",
                "price": 180,
                "estimated_eta_minutes": 18,
                "spice_level": 2,
                "veg_type": "veg",
                "jain_friendly": True,
                "is_safe_for_user": True,
            },
            {
                "id": "D0001",
                "name": "Mysore Masala Dosa",
                "price": 286,
                "estimated_eta_minutes": 22,
                "spice_level": 4,
                "veg_type": "veg",
                "jain_friendly": False,
                "is_safe_for_user": True,
            },
            {
                "id": "D0005",
                "name": "Idli Sambar",
                "price": 286,
                "estimated_eta_minutes": 25,
                "spice_level": 2,
                "veg_type": "veg",
                "jain_friendly": True,
                "is_safe_for_user": True,
            },
        ],
    }
    compact_lunch_menu = _compact_tool_result_for_llm(
        "get_menu", menu_payload, preferred_meal="main_meal"
    )
    assert [d["id"] for d in compact_lunch_menu["dishes"]] == ["D0001", "D0005"]
    assert all(d["meal"] == "main_meal" for d in compact_lunch_menu["dishes"])

    # When menu ONLY has snacks (Dabeli, Vada Pav, Bhel Puri), flag no_main_meal_on_menu
    snack_only_menu = {
        "ok": True,
        "restaurant": {
            "id": "R005",
            "name": "Tadka Junction 5",
            "cuisine": "Street Food",
            "rating": 4.5,
            "is_open": True,
        },
        "dishes": [
            {
                "id": "D0105",
                "name": "Dabeli",
                "price": 143,
                "estimated_eta_minutes": 20,
                "spice_level": 2,
                "veg_type": "veg",
                "jain_friendly": False,
                "is_safe_for_user": True,
            },
            {
                "id": "D0106",
                "name": "Bhel Puri",
                "price": 114,
                "estimated_eta_minutes": 22,
                "spice_level": 3,
                "veg_type": "veg",
                "jain_friendly": False,
                "is_safe_for_user": True,
            },
        ],
    }
    compact_snack_fallback = _compact_tool_result_for_llm(
        "get_menu", snack_only_menu, preferred_meal="main_meal"
    )
    assert compact_snack_fallback.get("no_main_meal_on_menu") is True
    assert "no safe main meal" in compact_snack_fallback.get("note", "").lower()


def test_chat_budget_clears_on_clear_cart_remove_last_item_and_new_chat_keeping_profile_budget(
    client: TestClient,
) -> None:
    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Bengaluru", "budget": 500},
    )
    assert tok_resp.status_code == 200
    headers = auth_headers(tok_resp.json()["token"])

    # 1. Add D0001 (₹343), then tighten chat budget to ₹300 -> blocks preview_order (₹343 > ₹300)
    add1 = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1},
        headers=headers,
    )
    assert add1.status_code == 200
    tightened = client.get("/api/cart", params={"max_budget": 300}, headers=headers)
    assert tightened.status_code == 200
    assert tightened.json()["cart"]["effective_max_budget"] == 300

    pv_blocked = client.post(
        "/api/orders/preview",
        json={"override_profile_budget": True},
        headers=headers,
    )
    assert pv_blocked.status_code == 422
    assert pv_blocked.json()["error_code"] == "BUDGET_EXCEEDED"

    # 2. Starting a New Chat removes the chat budget while keeping profile budget (₹500)!
    new_chat = client.post("/api/chat/sessions", json={}, headers=headers)
    assert new_chat.status_code == 201

    cart_after_new_chat = client.get("/api/cart", headers=headers).json()["cart"]
    assert cart_after_new_chat["effective_max_budget"] is None
    assert client.get("/api/profile", headers=headers).json()["default_budget"] == 500

    # Preview now succeeds because ₹343 <= profile budget ₹500!
    pv_ok = client.post("/api/orders/preview", json={}, headers=headers)
    assert pv_ok.status_code == 200

    # 3. Clearing the cart removes chat budget while keeping profile budget (₹500)!
    client.get("/api/cart", params={"max_budget": 250}, headers=headers)
    assert client.get("/api/cart", headers=headers).json()["cart"]["effective_max_budget"] == 250

    cleared = client.delete("/api/cart", headers=headers)
    assert cleared.status_code == 200
    assert cleared.json()["cart"]["effective_max_budget"] is None
    assert client.get("/api/profile", headers=headers).json()["default_budget"] == 500

    # 4. Removing the last cart item also clears chat budget while keeping profile budget!
    add4 = client.post(
        "/api/cart/items",
        json={"dish_id": "D0001", "quantity": 1, "max_budget": 350},
        headers=headers,
    )
    assert add4.status_code == 200
    assert client.get("/api/cart", headers=headers).json()["cart"]["effective_max_budget"] == 350

    removed = client.patch("/api/cart/items/D0001", json={"quantity": 0}, headers=headers)
    assert removed.status_code == 200
    assert removed.json()["cart"]["items"] == []
    assert removed.json()["cart"]["effective_max_budget"] is None
    assert client.get("/api/profile", headers=headers).json()["default_budget"] == 500


def test_two_biryani_restaurants_where_only_second_has_safe_veg_biryani(
    client: TestClient, db_session: Session
) -> None:
    """Two open biryani restaurants in Hyderabad: only the second has safe veg biryani.
    - search_restaurants returns up to 3 matching safe dishes per restaurant.
    - A first biryani restaurant (only nonveg/allergen-blocked biryani + salad) does NOT hide
      the second restaurant with safe veg biryani.
    - Alternatives are shown ONLY when zero matching biryani exists, clearly labelled 'Alternatives:'.
    """
    assert extract_requested_dish_keyword("need a veg biryani under 500") == "biryani"

    r_first = Restaurant(
        id="R901",
        name="Royal Biryani First",
        city="Hyderabad",
        cuisine="Biryani",
        description="Biryani restaurant in Hyderabad.",
        lat=17.385,
        lng=78.4867,
        rating=5.0,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    r_second = Restaurant(
        id="R902",
        name="Nizam Biryani Second",
        city="Hyderabad",
        cuisine="Biryani",
        description="Second biryani restaurant in Hyderabad.",
        lat=17.386,
        lng=78.488,
        rating=4.9,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    db_session.add_all([r_first, r_second])
    db_session.flush()
    db_session.add_all(
        [
            # First restaurant: biryanis are unsafe (nonveg or peanut); only salad is safe
            Dish(
                id="D9011",
                restaurant_id="R901",
                name="Hyderabadi Chicken Biryani",
                veg_type="nonveg",
                jain_friendly=False,
                spice_level=4,
                allergens=[],
                price=280,
                prep_minutes=15,
                rating=4.6,
            ),
            Dish(
                id="D9012",
                restaurant_id="R901",
                name="Paneer Biryani",
                veg_type="veg",
                jain_friendly=False,
                spice_level=3,
                allergens=["peanut"],
                price=260,
                prep_minutes=15,
                rating=4.5,
            ),
            Dish(
                id="D9013",
                restaurant_id="R901",
                name="Quinoa Salad",
                veg_type="veg",
                jain_friendly=True,
                spice_level=1,
                allergens=[],
                price=220,
                prep_minutes=10,
                rating=4.2,
            ),
            # Second restaurant: safe veg biryanis under ₹500!
            Dish(
                id="D9021",
                restaurant_id="R902",
                name="Veg Dum Biryani",
                veg_type="veg",
                jain_friendly=False,
                spice_level=3,
                allergens=[],
                price=290,
                prep_minutes=15,
                rating=4.7,
            ),
            Dish(
                id="D9022",
                restaurant_id="R902",
                name="Paneer Biryani",
                veg_type="veg",
                jain_friendly=False,
                spice_level=4,
                allergens=[],
                price=310,
                prep_minutes=18,
                rating=4.6,
            ),
        ]
    )
    db_session.commit()

    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": ["peanut"], "city": "Hyderabad", "budget": 500},
    )
    assert tok_resp.status_code == 200
    headers = auth_headers(tok_resp.json()["token"])

    # 1. Dish query "veg biryani" across ALL open Hyderabad restaurants:
    #    - skips R901 (no safe veg biryani)
    #    - returns R902 with up to 3 matching safe veg biryani dishes!
    resp = client.get(
        "/api/restaurants",
        params={"query": "veg biryani", "max_dish_price": 500, "limit": 20},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    rest_ids = [r["id"] for r in body["restaurants"]]
    assert "R901" not in rest_ids
    assert "R902" in rest_ids

    r902_out = next(r for r in body["restaurants"] if r["id"] == "R902")
    assert 1 <= len(r902_out["matching_dishes"]) <= 3
    matched_ids = {d["dish_id"] for d in r902_out["matching_dishes"]}
    assert matched_ids == {"D9021", "D9022"}
    for md in r902_out["matching_dishes"]:
        assert md["veg_type"] == "veg"
        assert md["price"] <= 500
        assert md["estimated_eta_minutes"] > 0
        assert isinstance(md["spice_level"], int)

    # 2. Even if searched by cuisine="Biryani" without query (returning both R901 & R902),
    #    compaction and code-built suggestions check ALL restaurants and pick R902's biryanis!
    cuisine_resp = client.get(
        "/api/restaurants",
        params={"cuisine": "Biryani", "max_dish_price": 500, "limit": 10},
        headers=headers,
    ).json()
    compact = _compact_tool_result_for_llm(
        "search_restaurants",
        cuisine_resp,
        preferred_meal="main_meal",
        requested_dish="biryani",
    )
    compact_ids = [r["id"] for r in compact["restaurants"]]
    assert "R902" in compact_ids
    assert "R901" not in compact_ids

    reply = _build_suggestions_reply_from_menus(
        [],
        cart_summary=None,
        preferred_meal="main_meal",
        requested_dish="biryani",
        search_results=[cuisine_resp],
    )
    assert "Veg Dum Biryani" in reply
    assert "Nizam Biryani Second" in reply
    assert "Quinoa Salad" not in reply
    assert "Alternatives:" not in reply
    assert "Which one would you like?" in reply

    # 3. When ZERO safe biryani exists across checked restaurants, clearly label "Alternatives:"
    only_salad_search = {
        "ok": True,
        "restaurants": [
            {
                "id": "R901",
                "name": "Royal Biryani First",
                "cuisine": "Biryani",
                "is_open": True,
                "matching_dishes": [
                    {
                        "dish_id": "D9013",
                        "name": "Quinoa Salad",
                        "price": 220,
                        "estimated_eta_minutes": 18,
                        "spice_level": 1,
                    }
                ],
            }
        ],
    }
    alt_reply = _build_suggestions_reply_from_menus(
        [],
        cart_summary=None,
        preferred_meal="main_meal",
        requested_dish="biryani",
        search_results=[only_salad_search],
    )
    assert "No safe biryani" in alt_reply
    assert "Alternatives:" in alt_reply
    assert "Quinoa Salad" in alt_reply


def test_higher_rated_name_only_restaurant_does_not_hide_lower_rated_real_veg_biryani(
    client: TestClient, db_session: Session
) -> None:
    """Dish-name matches rank above restaurant-name matches; a higher-rated 'Biryani Hub'
    with no biryani must never count as a biryani match or hide a lower-rated open restaurant
    that has an actual safe veg biryani. Closed restaurants remain excluded.
    """
    high_rated_name_only = Restaurant(
        id="R910",
        name="Biryani Hub Supreme",
        city="Hyderabad",
        cuisine="Healthy",
        description="Salads and chaat only.",
        lat=17.385,
        lng=78.4867,
        rating=5.0,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    low_rated_real_biryani = Restaurant(
        id="R911",
        name="Spice Kitchen",
        city="Hyderabad",
        cuisine="North Indian",
        description="Home-style Indian dishes.",
        lat=17.386,
        lng=78.488,
        rating=3.6,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    closed_biryani = Restaurant(
        id="R912",
        name="Midnight Biryani",
        city="Hyderabad",
        cuisine="Biryani",
        description="Currently closed.",
        lat=17.385,
        lng=78.487,
        rating=4.9,
        open_hours="18:00-23:00",
        is_open=False,
        price_band=2,
    )
    high_rated_samosa_name = Restaurant(
        id="R913",
        name="Samosa Palace",
        city="Hyderabad",
        cuisine="Healthy",
        description="Healthy bowls only.",
        lat=17.385,
        lng=78.487,
        rating=5.0,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    low_rated_real_samosa = Restaurant(
        id="R914",
        name="Corner Express",
        city="Hyderabad",
        cuisine="Street Food",
        description="Fresh snacks.",
        lat=17.386,
        lng=78.488,
        rating=3.5,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=1,
    )
    db_session.add_all(
        [
            high_rated_name_only,
            low_rated_real_biryani,
            closed_biryani,
            high_rated_samosa_name,
            low_rated_real_samosa,
        ]
    )
    db_session.flush()
    db_session.add_all(
        [
            # Higher-rated 'Biryani Hub Supreme' has ONLY salads/chaat (no biryani at all)
            Dish(
                id="D9101",
                restaurant_id="R910",
                name="Quinoa Salad",
                veg_type="veg",
                jain_friendly=True,
                spice_level=1,
                allergens=[],
                price=110,
                prep_minutes=10,
                rating=4.8,
            ),
            Dish(
                id="D9102",
                restaurant_id="R910",
                name="Sprouts Chaat",
                veg_type="veg",
                jain_friendly=True,
                spice_level=2,
                allergens=[],
                price=100,
                prep_minutes=10,
                rating=4.7,
            ),
            # Lower-rated 'Spice Kitchen' has the actual safe veg biryani
            Dish(
                id="D9111",
                restaurant_id="R911",
                name="Veg Dum Biryani",
                veg_type="veg",
                jain_friendly=False,
                spice_level=3,
                allergens=[],
                price=290,
                prep_minutes=15,
                rating=4.5,
            ),
            # Closed restaurant has a cheap veg biryani — must remain excluded
            Dish(
                id="D9121",
                restaurant_id="R912",
                name="Veg Dum Biryani",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                allergens=[],
                price=200,
                prep_minutes=12,
                rating=4.9,
            ),
            # Generic query ranking check (dish match > restaurant-name match)
            Dish(
                id="D9131",
                restaurant_id="R913",
                name="Green Detox Bowl",
                veg_type="veg",
                jain_friendly=True,
                spice_level=1,
                allergens=[],
                price=200,
                prep_minutes=10,
                rating=4.8,
            ),
            Dish(
                id="D9141",
                restaurant_id="R914",
                name="Punjabi Samosa",
                veg_type="veg",
                jain_friendly=False,
                spice_level=3,
                allergens=[],
                price=80,
                prep_minutes=10,
                rating=4.4,
            ),
        ]
    )
    db_session.commit()

    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Hyderabad", "budget": 500},
    )
    assert tok_resp.status_code == 200
    headers = auth_headers(tok_resp.json()["token"])

    # 1. 'veg biryani' under ₹500 finds lower-rated R911, excludes name-only R910 and closed R912
    resp = client.get(
        "/api/restaurants",
        params={"query": "veg biryani", "max_dish_price": 500, "limit": 50},
        headers=headers,
    )
    assert resp.status_code == 200
    body = resp.json()
    rest_ids = [r["id"] for r in body["restaurants"]]
    assert "R910" not in rest_ids
    assert "R912" not in rest_ids
    assert "R911" in rest_ids
    for rest in body["restaurants"]:
        assert rest["is_open"] is True
        assert rest["matching_dishes"]
        assert all("biryani" in d["name"].lower() for d in rest["matching_dishes"])
        assert all(d["veg_type"] == "veg" and d["price"] <= 500 for d in rest["matching_dishes"])

    # 2. Even when price cap excludes all biryanis (₹120), R910 (salads ₹100) still never matches
    tight_resp = client.get(
        "/api/restaurants",
        params={"query": "veg biryani", "max_dish_price": 120, "limit": 50},
        headers=headers,
    )
    assert tight_resp.status_code == 200
    tight_ids = [r["id"] for r in tight_resp.json()["restaurants"]]
    assert "R910" not in tight_ids

    # 3. For any generic query, dish-name match (R914, rating 3.5) ranks above
    #    restaurant-name-only match (R913, rating 5.0)
    samosa_resp = client.get(
        "/api/restaurants",
        params={"query": "samosa", "limit": 20},
        headers=headers,
    )
    assert samosa_resp.status_code == 200
    samosa_ids = [r["id"] for r in samosa_resp.json()["restaurants"]]
    assert "R914" in samosa_ids
    if "R913" in samosa_ids:
        assert samosa_ids.index("R914") < samosa_ids.index("R913")


def test_price_preference_validation_cart_recheck_and_within_budget_first_suggestions(
    client: TestClient, db_session: Session
) -> None:
    """Profile default_budget (Price preference):
    - Validates whole numbers > 0 on PUT /api/profile; empty/clear removes the limit.
    - Lowering default_budget invalidates pending confirmations and rechecks the cart.
    - Over-budget preview still blocks with BUDGET_EXCEEDED and allows explicit override.
    - Suggestions rank within-budget safe dishes and restaurants first.
    """
    r_expensive = Restaurant(
        id="R920",
        name="Velvet Kitchen",
        city="Pune",
        cuisine="North Indian",
        description="North Indian dishes.",
        lat=18.5204,
        lng=73.8567,
        rating=5.0,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=3,
    )
    r_affordable = Restaurant(
        id="R921",
        name="Budget Bites",
        city="Pune",
        cuisine="North Indian",
        description="Affordable North Indian dishes.",
        lat=18.521,
        lng=73.857,
        rating=3.7,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=1,
    )
    db_session.add_all([r_expensive, r_affordable])
    db_session.flush()
    db_session.add_all(
        [
            Dish(
                id="D9201",
                restaurant_id="R920",
                name="Saffron Truffle Thali",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                allergens=[],
                price=450,
                prep_minutes=12,
                rating=4.9,
            ),
            Dish(
                id="D9202",
                restaurant_id="R920",
                name="Simple Dal Bowl",
                veg_type="veg",
                jain_friendly=False,
                spice_level=1,
                allergens=[],
                price=240,
                prep_minutes=15,
                rating=4.3,
            ),
            Dish(
                id="D9211",
                restaurant_id="R921",
                name="Homestyle Veg Thali",
                veg_type="veg",
                jain_friendly=False,
                spice_level=2,
                allergens=[],
                price=250,
                prep_minutes=14,
                rating=4.4,
            ),
        ]
    )
    db_session.commit()

    tok_resp = client.post(
        "/api/eval/token",
        json={"diet": "veg", "allergens": [], "city": "Pune"},
    )
    assert tok_resp.status_code == 200
    headers = auth_headers(tok_resp.json()["token"])

    # 1. Invalid whole-number budgets are rejected on backend PUT /api/profile
    for bad in [0, -50, 12.5, "abc", "0", True]:
        bad_resp = client.put(
            "/api/profile",
            json={"default_budget": bad},
            headers=headers,
        )
        assert bad_resp.status_code == 422, f"Expected 422 for default_budget={bad!r}"

    # 2. Add ₹450 dish and create a pending preview confirmation while no limit is set
    add_res = client.post(
        "/api/cart/items",
        json={"dish_id": "D9201", "quantity": 1},
        headers=headers,
    )
    assert add_res.status_code == 200

    pv_before = client.post("/api/orders/preview", json={}, headers=headers)
    assert pv_before.status_code == 200
    old_conf_id = pv_before.json()["confirmation_id"]
    assert old_conf_id

    # 3. Set Price preference (default_budget = ₹300):
    #    - updates default_budget & bumps profile_version
    #    - rechecks cart and returns over-budget warning
    #    - invalidates old confirmation_id
    upd = client.put(
        "/api/profile",
        json={"default_budget": 300},
        headers=headers,
    )
    assert upd.status_code == 200
    upd_body = upd.json()
    assert upd_body["default_budget"] == 300
    assert any("exceeds your maximum budget" in w.lower() for w in upd_body["warnings"])

    stale_place = client.post(
        "/api/orders",
        json={"confirmation_id": old_conf_id},
        headers=headers,
    )
    assert stale_place.status_code in (409, 422)

    # 4. Over-budget block and explicit override rules remain unchanged
    pv_blocked = client.post("/api/orders/preview", json={}, headers=headers)
    assert pv_blocked.status_code == 422
    assert pv_blocked.json()["error_code"] == "BUDGET_EXCEEDED"
    assert pv_blocked.json()["exceeds_profile_budget"] is True

    pv_override = client.post(
        "/api/orders/preview",
        json={"override_profile_budget": True},
        headers=headers,
    )
    assert pv_override.status_code == 200

    # 5. Suggestions prioritize within-budget dishes (<= ₹300) first:
    #    - In get_menu on R920, ₹240 dish ranks ahead of ₹450 dish
    menu_res = client.get("/api/restaurants/R920/menu", headers=headers)
    assert menu_res.status_code == 200
    menu_dishes = menu_res.json()["dishes"]
    assert menu_dishes[0]["id"] == "D9202"
    assert menu_dishes[0]["price"] == 240

    #    - In search_restaurants for "thali", R921 (₹250, within budget) ranks ahead of
    #      higher-rated R920 (₹450, over budget), while R920 remains discoverable
    search_res = client.get(
        "/api/restaurants",
        params={"query": "thali", "limit": 50},
        headers=headers,
    )
    assert search_res.status_code == 200
    rest_ids = [r["id"] for r in search_res.json()["restaurants"]]
    assert "R921" in rest_ids and "R920" in rest_ids
    assert rest_ids.index("R921") < rest_ids.index("R920")

    #    - Code-built suggestions also put within-budget ₹250 thali first
    two_rests_only = {
        "ok": True,
        "restaurants": [
            r for r in search_res.json()["restaurants"] if r["id"] in ("R920", "R921")
        ],
    }
    reply = _build_suggestions_reply_from_menus(
        [],
        cart_summary=None,
        preferred_budget=300,
        search_results=[two_rests_only],
    )
    assert reply.index("Homestyle Veg Thali") < reply.index("Saffron Truffle Thali")

    # 6. Clearing default_budget removes the limit (no limit)
    cleared = client.put(
        "/api/profile",
        json={"clear_default_budget": True},
        headers=headers,
    )
    assert cleared.status_code == 200
    assert cleared.json()["default_budget"] is None


