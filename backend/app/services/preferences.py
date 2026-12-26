from __future__ import annotations

from collections import Counter

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Dish, Order, Restaurant, User


def build_preference_summary(session: Session, user: User, max_orders: int = 10) -> str:
    """Summarize past completed/non-cancelled orders for Genie preference memory ('my usual')."""
    orders = list(
        session.scalars(
            select(Order)
            .options(selectinload(Order.items))
            .where(Order.user_id == user.id, Order.cancelled_at.is_(None))
            .order_by(Order.placed_at.desc())
            .limit(max_orders)
        ).all()
    )
    if not orders:
        return "No past orders yet."

    rest_ids = {o.restaurant_id for o in orders}
    dish_ids = {it.dish_id for o in orders for it in o.items}
    rest_map = {
        r.id: r for r in session.scalars(select(Restaurant).where(Restaurant.id.in_(rest_ids))).all()
    }
    dish_map = {
        d.id: d for d in session.scalars(select(Dish).where(Dish.id.in_(dish_ids))).all()
    }

    rest_counts: Counter[str] = Counter()
    dish_counts: Counter[tuple[str, str, str]] = Counter()
    cuisine_counts: Counter[str] = Counter()
    spice_values: list[int] = []

    for order in orders:
        rest = rest_map.get(order.restaurant_id)
        rest_name = rest.name if rest else order.restaurant_id
        rest_counts[f"{rest_name} ({order.restaurant_id})"] += 1
        if rest:
            cuisine_counts[rest.cuisine] += 1
        for item in order.items:
            dish_counts[(order.restaurant_id, item.dish_id, item.dish_name)] += item.quantity
            d = dish_map.get(item.dish_id)
            if d is not None:
                spice_values.append(d.spice_level)

    top_rests = ", ".join(f"{name} x{cnt}" for name, cnt in rest_counts.most_common(3))
    top_dishes = ", ".join(
        f"{dname} (dish_id={did}, restaurant_id={rid}, qty_ordered={cnt})"
        for (rid, did, dname), cnt in dish_counts.most_common(5)
    )
    top_cuisines = ", ".join(c for c, _ in cuisine_counts.most_common(3))
    avg_spice = round(sum(spice_values) / len(spice_values), 1) if spice_values else None

    most_recent = orders[0]
    recent_rest = rest_map.get(most_recent.restaurant_id)
    recent_items = ", ".join(
        f"{it.quantity}x {it.dish_name} ({it.dish_id})" for it in most_recent.items
    )

    lines = [
        f"Past non-cancelled orders: {len(orders)}",
        (f"Most recent order ('my usual'): {recent_rest.name if recent_rest else most_recent.restaurant_id} "
        f"({most_recent.restaurant_id}) -> {recent_items} (total ₹{most_recent.total_rupees})"),
        f"Top restaurants: {top_rests}",
        f"Frequently ordered dishes: {top_dishes}",
    ]
    if top_cuisines:
        lines.append(f"Favorite cuisines: {top_cuisines}")
    if avg_spice is not None:
        lines.append(f"Typical spice level: {avg_spice}/5")
    return "\n".join(lines)
