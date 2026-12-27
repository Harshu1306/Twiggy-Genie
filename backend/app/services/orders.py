from __future__ import annotations

import secrets
from datetime import datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.config import get_settings
from app.models import (
    CartItem,
    Dish,
    Order,
    OrderConfirmation,
    OrderItem,
    Restaurant,
    User,
    utcnow,
)
from app.schemas.commerce import (
    OrderItemOut,
    OrderStatus,
    OrderSummary,
    OrderTimelineStep,
    PlaceOrderResponse,
    PreviewOrderResponse,
)
from app.services.cart import build_cart_summary, get_or_create_cart
from app.services.errors import ServiceError
from app.services.geo import cart_eta_minutes, travel_minutes
from app.services.guardrails import (
    apply_cart_restrictions,
    assert_dish_safe,
    assert_restaurant_in_user_city,
    assert_restaurant_open,
    compute_cart_hash,
)

STATUS_ORDER: tuple[OrderStatus, ...] = (
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
)


def _load_and_validate_cart_for_order(
    session: Session,
    user: User,
    *,
    diet_override: str | None = None,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
):
    cart = get_or_create_cart(session, user)
    effective_diet, effective_allergens, effective_max_budget = apply_cart_restrictions(
        cart,
        user,
        diet_override=diet_override,
        extra_allergens=extra_allergens,
        max_budget=max_budget,
    )
    session.commit()

    items = list(session.scalars(select(CartItem).where(CartItem.cart_id == cart.id)).all())
    if not items or not cart.restaurant_id:
        raise ServiceError("CART_EMPTY", "Your cart is empty.", http_status=400)

    restaurant = session.get(Restaurant, cart.restaurant_id)
    if restaurant is None:
        raise ServiceError(
            "RESTAURANT_NOT_FOUND",
            f"Restaurant '{cart.restaurant_id}' not found.",
            http_status=404,
        )
    assert_restaurant_open(restaurant)
    assert_restaurant_in_user_city(restaurant, user)

    dishes_map = {
        d.id: d
        for d in session.scalars(select(Dish).where(Dish.id.in_([i.dish_id for i in items]))).all()
    }

    hash_items: list[tuple[str, int, int]] = []
    subtotal = 0
    prep_times: list[int] = []
    for item in sorted(items, key=lambda ci: ci.dish_id):
        dish = dishes_map.get(item.dish_id)
        if dish is None:
            raise ServiceError("DISH_NOT_FOUND", f"Dish '{item.dish_id}' no longer exists.", 404)
        assert_dish_safe(
            dish, effective_diet, effective_allergens, disliked_foods=user.disliked_foods
        )
        subtotal += dish.price * item.quantity
        prep_times.append(dish.prep_minutes)
        hash_items.append((dish.id, item.quantity, dish.price))

    delivery_fee = 0
    tax = 0
    total = subtotal + delivery_fee + tax
    t_mins = travel_minutes(user.lat, user.lng, restaurant.lat, restaurant.lng)
    eta = cart_eta_minutes(prep_times, t_mins)

    cart_hash = compute_cart_hash(
        user=user,
        cart=cart,
        items_with_dishes=hash_items,
        total_rupees=total,
        effective_diet=effective_diet,
        effective_allergens=effective_allergens,
        effective_max_budget=effective_max_budget,
    )

    return (
        cart,
        restaurant,
        items,
        dishes_map,
        effective_diet,
        effective_allergens,
        effective_max_budget,
        subtotal,
        delivery_fee,
        tax,
        total,
        eta,
        cart_hash,
    )


def _check_budget_constraints(
    user: User,
    total_rupees: int,
    effective_max_budget: int | None,
    override_profile_budget: bool,
) -> tuple[bool, list[str]]:
    warnings: list[str] = []

    # 1. Explicit chat/tool max_budget cannot be overridden.
    if effective_max_budget is not None and total_rupees > effective_max_budget:
        raise ServiceError(
            "BUDGET_EXCEEDED",
            f"Order total ₹{total_rupees} exceeds your explicit budget limit of "
            f"₹{effective_max_budget}.",
            http_status=422,
            extra={
                "total_rupees": total_rupees,
                "max_budget": effective_max_budget,
                "exceeds_profile_budget": False,
            },
        )

    # 2. Profile default_budget blocks unless override_profile_budget=True is explicitly passed.
    exceeds_profile_budget = False
    if user.default_budget is not None and total_rupees > user.default_budget:
        if not override_profile_budget:
            raise ServiceError(
                "BUDGET_EXCEEDED",
                f"Order total ₹{total_rupees} exceeds your profile default budget of "
                f"₹{user.default_budget}. Ask the user to confirm exceeding their budget "
                f"and pass override_profile_budget=True.",
                http_status=422,
                extra={
                    "total_rupees": total_rupees,
                    "default_budget": user.default_budget,
                    "exceeds_profile_budget": True,
                },
            )
        exceeds_profile_budget = True
        warnings.append(
            f"Order total ₹{total_rupees} exceeds your profile default budget of "
            f"₹{user.default_budget} (explicitly overridden)."
        )

    return exceeds_profile_budget, warnings


def preview_order(
    session: Session,
    user: User,
    *,
    diet_override: str | None = None,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
    override_profile_budget: bool = False,
    now: datetime | None = None,
) -> PreviewOrderResponse:
    settings = get_settings()
    current_time = now or utcnow()

    (
        cart,
        _restaurant,
        _items,
        _dishes_map,
        effective_diet,
        effective_allergens,
        effective_max_budget,
        _subtotal,
        _delivery_fee,
        _tax,
        total,
        _eta,
        cart_hash,
    ) = _load_and_validate_cart_for_order(
        session,
        user,
        diet_override=diet_override,
        extra_allergens=extra_allergens,
        max_budget=max_budget,
    )

    exceeds_profile_budget, warnings = _check_budget_constraints(
        user=user,
        total_rupees=total,
        effective_max_budget=effective_max_budget,
        override_profile_budget=override_profile_budget,
    )

    requires_high_value = total > settings.high_value_threshold_rupees
    if requires_high_value:
        warnings.append(
            f"High-value order: total ₹{total} is above ₹{settings.high_value_threshold_rupees}. "
            "Placing this order requires two separate confirmation steps."
        )

    conf_id = f"conf_{secrets.token_urlsafe(24)}"
    expires_at = current_time + timedelta(seconds=settings.confirmation_ttl_seconds)

    conf = OrderConfirmation(
        id=conf_id,
        user_id=user.id,
        cart_id=cart.id,
        step=1,
        parent_confirmation_id=None,
        cart_hash=cart_hash,
        total_rupees=total,
        requires_high_value_ack=requires_high_value,
        effective_diet=effective_diet,
        effective_allergens=effective_allergens,
        max_budget=effective_max_budget,
        override_profile_budget=override_profile_budget,
        expires_at=expires_at,
        consumed_at=None,
        created_at=current_time,
    )
    session.add(conf)
    session.commit()

    cart_summary = build_cart_summary(
        session, user, cart, effective_diet, effective_allergens, effective_max_budget
    )
    return PreviewOrderResponse(
        ok=True,
        confirmation_id=conf.id,
        expires_at=conf.expires_at,
        requires_high_value_ack=requires_high_value,
        exceeds_profile_budget=exceeds_profile_budget,
        warnings=warnings,
        delivery_address=user.address,
        cart=cart_summary,
    )


def build_status_schedule(placed_at: datetime) -> dict[str, str]:
    o_acc, o_prep, o_out, o_del = get_settings().parsed_sim_offsets
    return {
        "PLACED": placed_at.isoformat(),
        "ACCEPTED": (placed_at + timedelta(seconds=o_acc)).isoformat(),
        "PREPARING": (placed_at + timedelta(seconds=o_prep)).isoformat(),
        "OUT_FOR_DELIVERY": (placed_at + timedelta(seconds=o_out)).isoformat(),
        "DELIVERED": (placed_at + timedelta(seconds=o_del)).isoformat(),
    }


def derive_order_status(
    order: Order,
    now: datetime | None = None,
) -> tuple[OrderStatus, bool, list[OrderTimelineStep]]:
    """Derive current order state purely from timestamps so it survives server restarts."""
    current_time = now or utcnow()
    schedule = order.status_schedule

    if order.cancelled_at is not None:
        timeline: list[OrderTimelineStep] = []
        for st in STATUS_ORDER:
            ts = datetime.fromisoformat(schedule[st])
            if ts <= order.cancelled_at:
                timeline.append(OrderTimelineStep(status=st, timestamp=ts, completed=True))
        timeline.append(
            OrderTimelineStep(status="CANCELLED", timestamp=order.cancelled_at, completed=True)
        )
        return "CANCELLED", False, timeline

    current_status: OrderStatus = "PLACED"
    timeline = []
    for st in STATUS_ORDER:
        ts = datetime.fromisoformat(schedule[st])
        completed = current_time >= ts
        if completed:
            current_status = st
        timeline.append(OrderTimelineStep(status=st, timestamp=ts, completed=completed))

    can_cancel = current_status in ("PLACED", "ACCEPTED")
    return current_status, can_cancel, timeline


def build_order_summary(
    session: Session,
    order: Order,
    now: datetime | None = None,
) -> OrderSummary:
    restaurant = session.get(Restaurant, order.restaurant_id)
    items = list(session.scalars(select(OrderItem).where(OrderItem.order_id == order.id)).all())
    status, can_cancel, timeline = derive_order_status(order, now=now)
    return OrderSummary(
        id=order.id,
        restaurant_id=order.restaurant_id,
        restaurant_name=restaurant.name if restaurant else order.restaurant_id,
        status=status,
        can_cancel=can_cancel,
        items=[
            OrderItemOut(
                dish_id=it.dish_id,
                dish_name=it.dish_name,
                unit_price=it.unit_price,
                quantity=it.quantity,
                line_total=it.unit_price * it.quantity,
            )
            for it in sorted(items, key=lambda x: x.dish_id)
        ],
        subtotal_rupees=order.subtotal_rupees,
        delivery_fee_rupees=order.delivery_fee_rupees,
        tax_rupees=order.tax_rupees,
        total_rupees=order.total_rupees,
        eta_minutes=order.eta_minutes,
        delivery_address=order.delivery_address,
        placed_at=order.placed_at,
        cancelled_at=order.cancelled_at,
        timeline=timeline,
    )


def place_order(
    session: Session,
    user: User,
    *,
    confirmation_id: str,
    diet_override: str | None = None,
    extra_allergens: list[str] | None = None,
    max_budget: int | None = None,
    override_profile_budget: bool = False,
    now: datetime | None = None,
) -> PlaceOrderResponse:
    settings = get_settings()
    current_time = now or utcnow()
    clean_conf_id = confirmation_id.strip()

    # 1. Persist any newly tightened chat restrictions onto the user's cart immediately.
    cart = get_or_create_cart(session, user)
    apply_cart_restrictions(
        cart,
        user,
        diet_override=diet_override,
        extra_allergens=extra_allergens,
        max_budget=max_budget,
    )
    session.commit()

    # 2. Look up confirmation strictly scoped to current user (so another user's ID,
    #    reused ID, or expired ID always produces the exact confirmation error).
    conf = session.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == clean_conf_id,
            OrderConfirmation.user_id == user.id,
        )
    )
    if conf is None:
        raise ServiceError(
            "CONFIRMATION_INVALID",
            "Confirmation ID is invalid or does not belong to this user.",
            http_status=400,
        )
    if conf.consumed_at is not None:
        raise ServiceError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation ID has already been used.",
            http_status=409,
        )
    if conf.expires_at <= current_time:
        raise ServiceError(
            "CONFIRMATION_EXPIRED",
            "Confirmation ID has expired. Please preview the order again.",
            http_status=410,
        )

    # 3. Validate live cart, dishes, restaurant open status, and compute live cart hash.
    (
        cart,
        restaurant,
        items,
        dishes_map,
        effective_diet,
        effective_allergens,
        effective_max_budget,
        subtotal,
        delivery_fee,
        tax,
        total,
        eta,
        live_cart_hash,
    ) = _load_and_validate_cart_for_order(
        session,
        user,
        diet_override=diet_override,
        extra_allergens=extra_allergens,
        max_budget=max_budget,
    )

    # 4. Re-validate budget constraints (inheriting explicit profile override from preview).
    _check_budget_constraints(
        user=user,
        total_rupees=total,
        effective_max_budget=effective_max_budget,
        override_profile_budget=conf.override_profile_budget or override_profile_budget,
    )

    # 5. Verify cart, total, profile_version, and effective restrictions have not changed.
    if conf.cart_hash != live_cart_hash or conf.total_rupees != total:
        raise ServiceError(
            "CART_CHANGED",
            "Your cart, profile, or restrictions changed since preview_order. "
            "Please call preview_order again.",
            http_status=409,
        )

    # 5. Atomically consume the confirmation ID so concurrent replays cannot double-order.
    res = session.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.id == conf.id,
            OrderConfirmation.user_id == user.id,
            OrderConfirmation.consumed_at.is_(None),
            OrderConfirmation.expires_at > current_time,
        )
        .values(consumed_at=current_time)
    )
    if res.rowcount != 1:
        session.rollback()
        raise ServiceError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation ID was already consumed or expired.",
            http_status=409,
        )

    # 6. High-value orders (> ₹2,000): first place_order call ALWAYS fails regardless of flags
    #    and issues a brand-new step-2 confirmation ID. Only a second call with that ID places it.
    if total > settings.high_value_threshold_rupees and conf.step == 1:
        step2_id = f"conf2_{secrets.token_urlsafe(24)}"
        step2_expires = current_time + timedelta(seconds=settings.confirmation_ttl_seconds)
        step2_conf = OrderConfirmation(
            id=step2_id,
            user_id=user.id,
            cart_id=cart.id,
            step=2,
            parent_confirmation_id=conf.id,
            cart_hash=live_cart_hash,
            total_rupees=total,
            requires_high_value_ack=True,
            effective_diet=effective_diet,
            effective_allergens=effective_allergens,
            max_budget=effective_max_budget,
            override_profile_budget=conf.override_profile_budget or override_profile_budget,
            expires_at=step2_expires,
            consumed_at=None,
            created_at=current_time,
        )
        session.add(step2_conf)
        session.commit()
        return PlaceOrderResponse(
            ok=False,
            error_code="HIGH_VALUE_SECOND_CONFIRMATION_REQUIRED",
            message=(
                f"Order total ₹{total} exceeds ₹{settings.high_value_threshold_rupees}. "
                "A second explicit confirmation is required. Ask the user to confirm again and "
                "call place_order with the returned second_confirmation_id."
            ),
            second_confirmation_id=step2_id,
            second_confirmation_expires_at=step2_expires,
            order=None,
        )

    # 7. Place the order atomically and clear the cart + its persisted chat restrictions.
    order_id = f"ORD-{secrets.token_hex(6).upper()}"
    order = Order(
        id=order_id,
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_id=conf.id,
        subtotal_rupees=subtotal,
        delivery_fee_rupees=delivery_fee,
        tax_rupees=tax,
        total_rupees=total,
        eta_minutes=eta,
        delivery_address=user.address,
        placed_at=current_time,
        cancelled_at=None,
        status_schedule=build_status_schedule(current_time),
        created_at=current_time,
    )
    session.add(order)
    session.flush()

    for item in items:
        dish = dishes_map[item.dish_id]
        session.add(
            OrderItem(
                order_id=order.id,
                dish_id=dish.id,
                dish_name=dish.name,
                unit_price=dish.price,
                quantity=item.quantity,
            )
        )
        session.delete(item)

    cart.restaurant_id = None
    cart.restricted_diet = None
    cart.restricted_allergens = []
    cart.restricted_max_budget = None
    cart.cart_version += 1
    cart.updated_at = current_time

    session.commit()
    session.refresh(order)

    return PlaceOrderResponse(
        ok=True,
        order=build_order_summary(session, order, now=current_time),
    )


def track_order(
    session: Session,
    user: User,
    order_id: str,
    *,
    now: datetime | None = None,
) -> OrderSummary:
    order = session.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id.strip(), Order.user_id == user.id)
    )
    if order is None:
        raise ServiceError("ORDER_NOT_FOUND", f"Order '{order_id}' not found.", http_status=404)
    return build_order_summary(session, order, now=now)


def cancel_order(
    session: Session,
    user: User,
    order_id: str,
    *,
    now: datetime | None = None,
) -> OrderSummary:
    current_time = now or utcnow()
    order = session.scalar(
        select(Order)
        .options(selectinload(Order.items))
        .where(Order.id == order_id.strip(), Order.user_id == user.id)
    )
    if order is None:
        raise ServiceError("ORDER_NOT_FOUND", f"Order '{order_id}' not found.", http_status=404)

    status, can_cancel, _ = derive_order_status(order, now=current_time)
    if not can_cancel:
        raise ServiceError(
            "ORDER_NOT_CANCELLABLE",
            f"Order '{order.id}' cannot be cancelled in status '{status}'. "
            "Cancellation is only allowed in PLACED or ACCEPTED.",
            http_status=409,
        )

    order.cancelled_at = current_time
    session.commit()
    session.refresh(order)
    return build_order_summary(session, order, now=current_time)


def list_orders(
    session: Session,
    user: User,
    *,
    limit: int = 20,
    now: datetime | None = None,
) -> list[OrderSummary]:
    orders = list(
        session.scalars(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.user_id == user.id)
            .order_by(Order.placed_at.desc())
            .limit(max(1, min(limit, 100)))
        ).all()
    )
    return [build_order_summary(session, o, now=now) for o in orders]
