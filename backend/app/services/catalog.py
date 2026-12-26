from __future__ import annotations

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models import Cart, Dish, Restaurant, User
from app.schemas.commerce import (
    DishOut,
    MenuResponse,
    RestaurantOut,
    RestaurantSearchResponse,
)
from app.services.errors import ServiceError
from app.services.geo import dish_eta_minutes, haversine_km, normalize_city, travel_minutes
from app.services.guardrails import (
    check_dish_safety,
    get_effective_restrictions,
    tighten_diet,
)


def _text_matches(query: str, text: str) -> bool:
    tokens = [t for t in query.strip().lower().split() if t]
    hay = text.lower()
    return all(tok in hay for tok in tokens)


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

    requested_diet = diet_override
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
    results: list[RestaurantOut] = []

    for rest in restaurants:
        dist_km = haversine_km(user.lat, user.lng, rest.lat, rest.lng)
        t_mins = travel_minutes(user.lat, user.lng, rest.lat, rest.lng)

        rest_name_or_cuisine_match = bool(
            query and _text_matches(query, f"{rest.name} {rest.cuisine}")
        )

        matching_dishes: list[tuple[Dish, int]] = []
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

            if query and not rest_name_or_cuisine_match and not _text_matches(query, dish.name):
                continue

            matching_dishes.append((dish, d_eta))

        if not matching_dishes:
            continue

        min_eta = min(eta for _, eta in matching_dishes)
        min_price = min(dish.price for dish, _ in matching_dishes)

        # Intentionally omit restaurant.description so untrusted text never reaches LLMs.
        results.append(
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
                matching_dish_count=len(matching_dishes),
            )
        )

    results.sort(key=lambda r: (-r.rating, r.estimated_eta_minutes, r.id))
    capped = results[: max(1, min(limit, 50))]

    return RestaurantSearchResponse(
        ok=True,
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

    return MenuResponse(
        ok=True,
        restaurant=rest_out,
        effective_diet=effective_diet,
        effective_allergens=effective_allergens,
        dishes=dish_items,
    )
