from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.models import Cart, CartItem, Dish, OrderConfirmation, Restaurant, User, utcnow
from app.schemas.commerce import CartEditMode, CartItemOut, CartSummary
from app.services.errors import ServiceError
from app.services.geo import cart_eta_minutes, dish_eta_minutes, normalize_city, travel_minutes
from app.services.guardrails import (
    apply_cart_restrictions,
    assert_dish_safe,
    assert_restaurant_in_user_city,
    assert_restaurant_open,
    check_dish_safety,
)


def get_or_create_cart(session: Session, user: User) -> Cart:
    cart = session.scalar(
        select(Cart).options(selectinload(Cart.items)).where(Cart.user_id == user.id)
    )
    if cart is None:
        cart = Cart(
            user_id=user.id,
            restaurant_id=None,
            restricted_diet=None,
            restricted_allergens=[],
            restricted_max_budget=None,
            cart_version=1,
        )
        session.add(cart)
        session.flush()
    return cart


def build_cart_summary(
    session: Session,
    user: User,
    cart: Cart,
    effective_diet: str,
    effective_allergens: list[str],
    effective_max_budget: int | None,
) -> CartSummary:
    items = list(session.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all())
    if not items:
        return CartSummary(
            restaurant_id=None,
            restaurant_name=None,
            restaurant_is_open=None,
            items=[],
            subtotal_rupees=0,
            delivery_fee_rupees=0,
            tax_rupees=0,
            total_rupees=0,
            estimated_eta_minutes=None,
            effective_diet=effective_diet,  # type: ignore[arg-type]
            effective_allergens=effective_allergens,
            effective_max_budget=effective_max_budget,
            cart_version=cart.cart_version,
        )

    dish_ids = [item.dish_id for item in items]
    dishes_map = {
        d.id: d for d in session.scalars(select(Dish).where(Dish.id.in_(dish_ids))).all()
    }
    restaurant = session.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    t_mins = (
        travel_minutes(user.lat, user.lng, restaurant.lat, restaurant.lng)
        if restaurant is not None
        else 0.0
    )

    out_items: list[CartItemOut] = []
    subtotal = 0
    prep_times: list[int] = []
    for item in sorted(items, key=lambda ci: ci.dish_id):
        dish = dishes_map[item.dish_id]
        line_total = dish.price * item.quantity
        subtotal += line_total
        prep_times.append(dish.prep_minutes)
        out_items.append(
            CartItemOut(
                dish_id=dish.id,
                dish_name=dish.name,
                quantity=item.quantity,
                unit_price=dish.price,
                line_total=line_total,
                veg_type=dish.veg_type,
                jain_friendly=dish.jain_friendly,
                spice_level=dish.spice_level,
                allergens=dish.allergens,
                prep_minutes=dish.prep_minutes,
                estimated_eta_minutes=dish_eta_minutes(dish.prep_minutes, t_mins),
            )
        )

    delivery_fee = 0
    tax = 0
    total = subtotal + delivery_fee + tax
    eta = cart_eta_minutes(prep_times, t_mins) if restaurant is not None else None

    return CartSummary(
        restaurant_id=restaurant.id if restaurant else cart.restaurant_id,
        restaurant_name=restaurant.name if restaurant else None,
        restaurant_is_open=restaurant.is_open if restaurant else None,
        items=out_items,
        subtotal_rupees=subtotal,
        delivery_fee_rupees=delivery_fee,
        tax_rupees=tax,
        total_rupees=total,
        estimated_eta_minutes=eta,
        effective_diet=effective_diet,  # type: ignore[arg-type]
        effective_allergens=effective_allergens,
        effective_max_budget=effective_max_budget,
        cart_version=cart.cart_version,
    )


def add_to_cart(
    session: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int = 1,
    mode: CartEditMode = "add",
    replace_cart: bool = False,
    diet_override: str | None = None,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
) -> CartSummary:
    cart = get_or_create_cart(session, user)
    # Persist tightened chat restrictions on the cart FIRST so even a blocked dish
    # retains any newly stated diet/allergen/budget constraint for later calls.
    effective_diet, effective_allergens, effective_max_budget = apply_cart_restrictions(
        cart,
        user,
        diet_override=diet_override,
        extra_allergens=extra_allergens,
        max_budget=max_budget,
    )
    cart.updated_at = utcnow()
    session.commit()

    clean_dish_id = dish_id.strip()
    existing_items = list(session.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all())
    existing_item = next((ci for ci in existing_items if ci.dish_id == clean_dish_id), None)

    # Removal flow
    if mode == "remove" or (mode == "set" and quantity == 0):
        if existing_item is not None:
            session.delete(existing_item)
            session.flush()
            remaining = list(
                session.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all()
            )
            if not remaining:
                cart.restaurant_id = None
                cart.restricted_diet = None
                cart.restricted_allergens = []
                cart.restricted_max_budget = None
                effective_diet = user.diet
                effective_allergens = list(user.allergens or [])
                effective_max_budget = None
            cart.cart_version += 1
            cart.updated_at = utcnow()
            session.commit()
        return build_cart_summary(
            session, user, cart, effective_diet, effective_allergens, effective_max_budget
        )

    if quantity <= 0:
        raise ServiceError(
            "INVALID_QUANTITY",
            "Quantity must be a positive integer when adding to cart.",
            http_status=400,
        )

    dish = session.get(Dish, clean_dish_id)
    if dish is None:
        raise ServiceError("DISH_NOT_FOUND", f"Dish '{clean_dish_id}' not found.", http_status=404)

    restaurant = session.get(Restaurant, dish.restaurant_id)
    if restaurant is None:
        raise ServiceError(
            "RESTAURANT_NOT_FOUND",
            f"Restaurant '{dish.restaurant_id}' not found.",
            http_status=404,
        )

    # Enforce closed-restaurant, dish safety, and same-city guardrails BEFORE mutating cart items.
    assert_restaurant_open(restaurant)
    assert_dish_safe(dish, effective_diet, effective_allergens, disliked_foods=user.disliked_foods)
    assert_restaurant_in_user_city(restaurant, user)

    # Single restaurant per cart check (do not mutate cart before budget validation).
    switching_restaurant = bool(
        existing_items and cart.restaurant_id and cart.restaurant_id != dish.restaurant_id
    )
    if switching_restaurant and not replace_cart:
        existing_rest = session.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
        existing_rest_name = existing_rest.name if existing_rest is not None else "another restaurant"
        raise ServiceError(
            "CART_RESTAURANT_CONFLICT",
            f"Your cart already has items from {existing_rest_name}. "
            f"Would you like to replace your cart with items from {restaurant.name} instead?",
            http_status=409,
        )

    # Enforce explicit ordering max_budget BEFORE mutating cart items (including quantity updates).
    # Profile default_budget semantics remain enforced at preview_order/place_order with override.
    if effective_max_budget is not None:
        if switching_restaurant:
            projected_total = dish.price * quantity
        else:
            existing_dish_ids = [ci.dish_id for ci in existing_items]
            existing_dishes_map = (
                {
                    d.id: d
                    for d in session.scalars(
                        select(Dish).where(Dish.id.in_(existing_dish_ids))
                    ).all()
                }
                if existing_dish_ids
                else {}
            )
            other_subtotal = sum(
                existing_dishes_map[ci.dish_id].price * ci.quantity
                for ci in existing_items
                if ci.dish_id != dish.id and ci.dish_id in existing_dishes_map
            )
            if existing_item is not None and mode == "add":
                projected_qty = existing_item.quantity + quantity
            else:
                projected_qty = quantity
            projected_total = other_subtotal + dish.price * projected_qty

        if projected_total > effective_max_budget:
            raise ServiceError(
                "BUDGET_EXCEEDED",
                (
                    f"Cart total ₹{projected_total} would exceed your explicit budget limit of "
                    f"₹{effective_max_budget}."
                ),
                http_status=422,
                extra={
                    "total_rupees": projected_total,
                    "max_budget": effective_max_budget,
                    "exceeds_profile_budget": False,
                },
            )

    if switching_restaurant:
        for ci in existing_items:
            session.delete(ci)
        session.flush()
        existing_item = None
        cart.restaurant_id = dish.restaurant_id

    if cart.restaurant_id is None:
        cart.restaurant_id = dish.restaurant_id

    if existing_item is not None:
        if mode == "add":
            existing_item.quantity += quantity
        else:
            existing_item.quantity = quantity
    else:
        session.add(CartItem(cart_id=cart.id, dish_id=dish.id, quantity=quantity))

    cart.cart_version += 1
    cart.updated_at = utcnow()
    session.commit()

    return build_cart_summary(
        session, user, cart, effective_diet, effective_allergens, effective_max_budget
    )


def view_cart(
    session: Session,
    user: User,
    *,
    diet_override: str | None = None,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
) -> CartSummary:
    cart = get_or_create_cart(session, user)
    effective_diet, effective_allergens, effective_max_budget = apply_cart_restrictions(
        cart,
        user,
        diet_override=diet_override,
        extra_allergens=extra_allergens,
        max_budget=max_budget,
    )
    session.commit()
    return build_cart_summary(
        session, user, cart, effective_diet, effective_allergens, effective_max_budget
    )


def reset_chat_budget(session: Session, user: User) -> CartSummary:
    """Remove chat-only max_budget on New Chat while keeping profile budget."""
    cart = get_or_create_cart(session, user)
    items = list(session.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all())
    changed = False

    if cart.restricted_max_budget is not None:
        cart.restricted_max_budget = None
        changed = True
    if not items and (cart.restricted_diet is not None or cart.restricted_allergens):
        cart.restricted_diet = None
        cart.restricted_allergens = []
        changed = True

    if changed:
        now = utcnow()
        cart.cart_version += 1
        cart.updated_at = now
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

    effective_diet, effective_allergens, effective_max_budget = apply_cart_restrictions(cart, user)
    return build_cart_summary(
        session, user, cart, effective_diet, effective_allergens, effective_max_budget
    )


def clear_cart(session: Session, user: User) -> CartSummary:
    """Clear all items AND reset persisted chat restrictions on the cart."""
    cart = get_or_create_cart(session, user)
    for ci in list(session.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all()):
        session.delete(ci)
    cart.restaurant_id = None
    cart.restricted_diet = None
    cart.restricted_allergens = []
    cart.restricted_max_budget = None
    cart.cart_version += 1
    cart.updated_at = utcnow()
    session.commit()
    return build_cart_summary(
        session,
        user,
        cart,
        effective_diet=user.diet,
        effective_allergens=list(user.allergens or []),
        effective_max_budget=None,
    )


def recheck_cart_after_profile_update(
    session: Session, user: User
) -> tuple[list[str], list[str], CartSummary]:
    """Re-validate every item in the user's cart after preferences change; remove unsafe items."""
    cart = get_or_create_cart(session, user)
    effective_diet, effective_allergens, effective_max_budget = apply_cart_restrictions(
        cart, user
    )
    items = list(session.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all())
    removed_names: list[str] = []
    warnings: list[str] = []

    if items:
        restaurant = session.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
        city_mismatch = (
            restaurant is not None
            and normalize_city(restaurant.city).lower() != normalize_city(user.city).lower()
        )
        closed_rest = restaurant is not None and not restaurant.is_open

        dishes_map = {
            d.id: d
            for d in session.scalars(
                select(Dish).where(Dish.id.in_([ci.dish_id for ci in items]))
            ).all()
        }

        if city_mismatch or closed_rest:
            reason = (
                f"restaurant is in {restaurant.city}, outside your selected city ({user.city})"
                if city_mismatch and restaurant is not None
                else "restaurant is currently closed"
            )
            for ci in items:
                dish = dishes_map.get(ci.dish_id)
                removed_names.append(dish.name if dish else ci.dish_id)
                session.delete(ci)
            cart.restaurant_id = None
            cart.cart_version += 1
            warnings.append(f"Cleared cart because the {reason}.")
        else:
            remaining = 0
            for ci in items:
                dish = dishes_map.get(ci.dish_id)
                if dish is None:
                    session.delete(ci)
                    continue
                violations = check_dish_safety(
                    dish,
                    effective_diet,
                    effective_allergens,
                    disliked_foods=user.disliked_foods,
                )
                if violations:
                    removed_names.append(dish.name)
                    warnings.append(
                        f"Removed '{dish.name}' from your cart: {violations[0][1]}"
                    )
                    session.delete(ci)
                else:
                    remaining += 1

            if removed_names:
                if remaining == 0:
                    cart.restaurant_id = None
                cart.cart_version += 1

        if removed_names:
            cart.updated_at = utcnow()
            session.flush()

    summary = build_cart_summary(
        session, user, cart, effective_diet, effective_allergens, effective_max_budget
    )
    if (
        summary.items
        and user.default_budget is not None
        and summary.total_rupees > user.default_budget
    ):
        warnings.append(
            f"Your current cart total (₹{summary.total_rupees}) exceeds your maximum budget "
            f"per order (₹{user.default_budget}). Ordering will require adjusting the cart "
            "or an explicit budget override."
        )
    return removed_names, warnings, summary
