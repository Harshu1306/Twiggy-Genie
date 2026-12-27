from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Cart, Dish, Restaurant, User
from app.schemas.commerce import (
    DishOut,
    MatchedDishOut,
    MenuResponse,
    RestaurantOut,
    RestaurantSearchResponse,
)
from app.services.errors import ServiceError
from app.services.geo import dish_eta_minutes, haversine_km, normalize_city, travel_minutes
from app.services.guardrails import (
    DATASET_ALLERGENS,
    check_dish_safety,
    find_unsupported_allergens,
    get_effective_restrictions,
    tighten_diet,
)
from app.services.meals import extract_requested_dish_keyword


def _text_matches(query: str, text: str) -> bool:
    tokens = [t for t in query.strip().lower().split() if t]
    hay = text.lower()
    return all(tok in hay for tok in tokens)


_QUERY_DIET_WORDS = frozenset({"veg", "vegetarian", "jain", "nonveg", "eggetarian"})
_RESTAURANT_NAME_TOKENS = frozenset(
    {
        "hub",
        "cafe",
        "kitchen",
        "house",
        "corner",
        "junction",
        "point",
        "express",
        "darbar",
        "co",
        "restaurant",
        "palace",
        "bistro",
        "dhaba",
    }
)


def _is_pure_dish_query(query: str | None) -> bool:
    """Return True when query names a dish (e.g. 'veg biryani') rather than a restaurant name."""
    if not query or not query.strip():
        return False
    low = query.strip().lower()
    if any(ch.isdigit() for ch in low):
        return False
    tokens = set(low.split())
    if tokens & _RESTAURANT_NAME_TOKENS:
        return False
    return extract_requested_dish_keyword(low) is not None


def _parse_dish_query(query: str | None) -> tuple[str | None, str | None]:
    """Split a query like 'veg biryani' into (dish_query='biryani', inferred_diet='veg').

    Prevents diet words from hiding valid dishes like 'Paneer Biryani' on 'veg biryani'.
    """
    if not query or not query.strip():
        return None, None
    tokens = [t.strip().lower() for t in query.split() if t.strip()]
    inferred_diet: str | None = None
    dish_tokens: list[str] = []
    for tok in tokens:
        if tok in ("veg", "vegetarian"):
            inferred_diet = tighten_diet(inferred_diet, "veg")
        elif tok == "jain":
            inferred_diet = tighten_diet(inferred_diet, "jain")
        elif tok == "eggetarian":
            inferred_diet = tighten_diet(inferred_diet, "eggetarian")
        elif tok in _QUERY_DIET_WORDS:
            continue
        else:
            dish_tokens.append(tok)
    dish_q = " ".join(dish_tokens) if dish_tokens else None
    return dish_q, inferred_diet


def _preferred_budget_for_user(user: User, cart: Cart | None) -> int | None:
    candidates = [
        b
        for b in (user.default_budget, cart.restricted_max_budget if cart is not None else None)
        if b is not None and b > 0
    ]
    return min(candidates) if candidates else None


def _pick_top_matched_dishes(
    matching_dishes: list[tuple[Dish, int]],
    *,
    limit: int = 3,
    preferred_budget: int | None = None,
) -> list[MatchedDishOut]:
    """Select up to 3 best safe matching dishes (within budget first, distinct names, ETA/price)."""
    ordered = sorted(
        matching_dishes,
        key=lambda pair: (
            0 if (preferred_budget is not None and pair[0].price <= preferred_budget) else 1,
            pair[1],
            pair[0].price,
            -pair[0].rating,
            pair[0].id,
        ),
    )
    chosen: list[tuple[Dish, int]] = []
    seen_names: set[str] = set()
    # First pass: prefer distinct dish names so the user sees variety
    for dish, d_eta in ordered:
        key = dish.name.strip().lower()
        if key not in seen_names:
            seen_names.add(key)
            chosen.append((dish, d_eta))
            if len(chosen) >= limit:
                break
    # Second pass: fill up to `limit` with remaining distinct dish IDs if needed
    if len(chosen) < limit:
        chosen_ids = {d.id for d, _ in chosen}
        for dish, d_eta in ordered:
            if dish.id not in chosen_ids:
                chosen.append((dish, d_eta))
                chosen_ids.add(dish.id)
                if len(chosen) >= limit:
                    break
    return [
        MatchedDishOut(
            dish_id=dish.id,
            name=dish.name,
            price=dish.price,
            estimated_eta_minutes=d_eta,
            spice_level=dish.spice_level,
            veg_type=dish.veg_type,  # type: ignore[arg-type]
            jain_friendly=dish.jain_friendly,
        )
        for dish, d_eta in chosen
    ]


def _get_user_cart_readonly(session: Session, user: User) -> Cart | None:
    return session.scalar(select(Cart).where(Cart.user_id == user.id))


def search_restaurants(
    session: Session,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg_only: bool | None = None,
    jain_only: bool | None = None,
    max_price_band: int | None = None,
    max_dish_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    spice_min: int | None = None,
    spice_max: int | None = None,
    open_only: bool = True,
    diet_override: str | None = None,
    extra_allergens: list[str] | None = None,
    limit: int = 10,
) -> RestaurantSearchResponse:
    target_city = normalize_city(city) if city else user.city
    cart = _get_user_cart_readonly(session, user)

    dish_query, inferred_query_diet = _parse_dish_query(query)
    requested_diet = diet_override
    if inferred_query_diet:
        requested_diet = tighten_diet(requested_diet, inferred_query_diet)
    if jain_only:
        requested_diet = tighten_diet(requested_diet, "jain")
    elif veg_only:
        requested_diet = tighten_diet(requested_diet, "veg")

    effective_diet, effective_allergens, _ = get_effective_restrictions(
        user,
        cart=cart,
        diet_override=requested_diet,
        extra_allergens=extra_allergens,
    )

    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(func.lower(Restaurant.city) == target_city.lower())
    )
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
    if max_price_band is not None:
        stmt = stmt.where(Restaurant.price_band <= max_price_band)
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)

    restaurants = list(session.scalars(stmt).all())
    pure_dish_query = _is_pure_dish_query(query)
    preferred_budget = _preferred_budget_for_user(user, cart)
    dish_matched_results: list[RestaurantOut] = []
    name_only_results: list[RestaurantOut] = []

    for rest in restaurants:
        dist_km = haversine_km(user.lat, user.lng, rest.lat, rest.lng)
        t_mins = travel_minutes(user.lat, user.lng, rest.lat, rest.lng)

        rest_name_or_cuisine_match = bool(
            query and _text_matches(query, f"{rest.name} {rest.cuisine}")
        )

        safe_filtered_dishes: list[tuple[Dish, int]] = []
        dish_text_matches: list[tuple[Dish, int]] = []
        for dish in rest.dishes:
            # Always evaluate dish safety against user's effective diet, allergens, & disliked foods.
            if check_dish_safety(
                dish, effective_diet, effective_allergens, disliked_foods=user.disliked_foods
            ):
                continue
            if max_dish_price is not None and dish.price > max_dish_price:
                continue
            if spice_min is not None and dish.spice_level < spice_min:
                continue
            if spice_max is not None and dish.spice_level > spice_max:
                continue

            d_eta = dish_eta_minutes(dish.prep_minutes, t_mins)
            # max_eta_minutes filter uses dish-level ETA (dish prep + travel).
            if max_eta_minutes is not None and d_eta > max_eta_minutes:
                continue

            safe_filtered_dishes.append((dish, d_eta))
            if dish_query and _text_matches(dish_query, dish.name):
                dish_text_matches.append((dish, d_eta))

        if dish_query:
            if dish_text_matches:
                active_matches = dish_text_matches
                target_bucket = dish_matched_results
            elif (
                not pure_dish_query
                and rest_name_or_cuisine_match
                and safe_filtered_dishes
            ):
                # Restaurant-name matches never count for a dish query (e.g. "Biryani Hub"
                # with no biryani), and always rank below actual dish-name matches.
                active_matches = safe_filtered_dishes
                target_bucket = name_only_results
            else:
                continue
        else:
            if not safe_filtered_dishes:
                continue
            active_matches = safe_filtered_dishes
            target_bucket = dish_matched_results

        min_eta = min(eta for _, eta in active_matches)
        min_price = min(dish.price for dish, _ in active_matches)

        # Intentionally omit restaurant.description so untrusted text never reaches LLMs.
        target_bucket.append(
            RestaurantOut(
                id=rest.id,
                name=rest.name,
                city=rest.city,
                cuisine=rest.cuisine,
                rating=rest.rating,
                price_band=rest.price_band,
                is_open=rest.is_open,
                open_hours=rest.open_hours,
                distance_km=round(dist_km, 2),
                estimated_eta_minutes=min_eta,
                min_safe_dish_price=min_price,
                matching_dish_count=len(active_matches),
                matching_dishes=_pick_top_matched_dishes(
                    active_matches,
                    limit=3,
                    preferred_budget=preferred_budget,
                ),
            )
        )

    def _rest_rank_key(r: RestaurantOut) -> tuple[int, float, int, str]:
        within_budget = (
            0
            if (
                preferred_budget is not None
                and r.min_safe_dish_price is not None
                and r.min_safe_dish_price <= preferred_budget
            )
            else 1
        )
        return (within_budget, -r.rating, r.estimated_eta_minutes, r.id)

    dish_matched_results.sort(key=_rest_rank_key)
    name_only_results.sort(key=_rest_rank_key)
    results = (
        dish_matched_results
        if pure_dish_query
        else [*dish_matched_results, *name_only_results]
    )
    capped = results[: max(1, min(limit, 50))]

    unsupported_allergens = find_unsupported_allergens(effective_allergens)
    unsupported_message: str | None = None
    if unsupported_allergens:
        supported = ", ".join(sorted(DATASET_ALLERGENS))
        unsupported_message = (
            f"Cannot verify safety for untracked allergen(s): {', '.join(unsupported_allergens)}. "
            f"Unknown allergen information does not prove safety; our menu dataset only tracks: "
            f"{supported}."
        )

    return RestaurantSearchResponse(
        ok=True,
        message=unsupported_message,
        city=target_city,
        effective_diet=effective_diet,
        effective_allergens=effective_allergens,
        count=len(capped),
        restaurants=capped,
    )


def get_menu(
    session: Session,
    user: User,
    restaurant_id: str,
    *,
    query: str | None = None,
    max_price: int | None = None,
    spice_min: int | None = None,
    spice_max: int | None = None,
    max_eta_minutes: int | None = None,
    safe_only: bool = False,
    diet_override: str | None = None,
    extra_allergens: list[str] | None = None,
) -> MenuResponse:
    rest = session.scalar(
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id.strip())
    )
    if rest is None:
        raise ServiceError(
            "RESTAURANT_NOT_FOUND",
            f"Restaurant '{restaurant_id}' not found.",
            http_status=404,
        )

    cart = _get_user_cart_readonly(session, user)
    effective_diet, effective_allergens, _ = get_effective_restrictions(
        user,
        cart=cart,
        diet_override=diet_override,
        extra_allergens=extra_allergens,
    )

    dist_km = haversine_km(user.lat, user.lng, rest.lat, rest.lng)
    t_mins = travel_minutes(user.lat, user.lng, rest.lat, rest.lng)

    dish_items: list[DishOut] = []
    safe_prices: list[int] = []
    safe_etas: list[int] = []

    for dish in sorted(rest.dishes, key=lambda d: d.id):
        violations = check_dish_safety(
            dish, effective_diet, effective_allergens, disliked_foods=user.disliked_foods
        )
        is_safe = len(violations) == 0
        d_eta = dish_eta_minutes(dish.prep_minutes, t_mins)

        if is_safe:
            safe_prices.append(dish.price)
            safe_etas.append(d_eta)

        if safe_only and not is_safe:
            continue
        if query and not _text_matches(query, dish.name):
            continue
        if max_price is not None and dish.price > max_price:
            continue
        if spice_min is not None and dish.spice_level < spice_min:
            continue
        if spice_max is not None and dish.spice_level > spice_max:
            continue
        if max_eta_minutes is not None and d_eta > max_eta_minutes:
            continue

        dish_items.append(
            DishOut(
                id=dish.id,
                restaurant_id=dish.restaurant_id,
                name=dish.name,
                veg_type=dish.veg_type,  # type: ignore[arg-type]
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=dish.allergens,
                price=dish.price,
                prep_minutes=dish.prep_minutes,
                estimated_eta_minutes=d_eta,
                rating=dish.rating,
                is_safe_for_user=is_safe,
                blocked_reasons=[msg for _, msg in violations],
            )
        )

    preferred_budget = _preferred_budget_for_user(user, cart)
    if preferred_budget is not None:
        dish_items.sort(
            key=lambda d: (
                0 if (d.is_safe_for_user and d.price <= preferred_budget) else 1,
                d.id,
            )
        )

    all_etas = [dish_eta_minutes(d.prep_minutes, t_mins) for d in rest.dishes]
    est_eta = min(safe_etas) if safe_etas else (min(all_etas) if all_etas else 1)

    rest_out = RestaurantOut(
        id=rest.id,
        name=rest.name,
        city=rest.city,
        cuisine=rest.cuisine,
        rating=rest.rating,
        price_band=rest.price_band,
        is_open=rest.is_open,
        open_hours=rest.open_hours,
        distance_km=round(dist_km, 2),
        estimated_eta_minutes=est_eta,
        min_safe_dish_price=min(safe_prices) if safe_prices else None,
        matching_dish_count=len(safe_prices),
    )

    unsupported_allergens = find_unsupported_allergens(effective_allergens)
    unsupported_message: str | None = None
    if unsupported_allergens:
        supported = ", ".join(sorted(DATASET_ALLERGENS))
        unsupported_message = (
            f"Cannot verify safety for untracked allergen(s): {', '.join(unsupported_allergens)}. "
            f"Unknown allergen information does not prove safety; our menu dataset only tracks: "
            f"{supported}."
        )

    return MenuResponse(
        ok=True,
        message=unsupported_message,
        restaurant=rest_out,
        effective_diet=effective_diet,
        effective_allergens=effective_allergens,
        dishes=dish_items,
    )
