from __future__ import annotations

from typing import Literal

from mcp.server.mcpserver import MCPServer
from sqlalchemy.orm import Session

from app.db import get_session_factory
from app.mcp_server.auth import current_mcp_user_id
from app.models import User
from app.schemas.auth import DietType
from app.schemas.commerce import (
    CancelOrderResponse,
    CartEditMode,
    CartResponse,
    MenuResponse,
    PlaceOrderResponse,
    PreviewOrderResponse,
    RestaurantSearchResponse,
    TrackOrderResponse,
)
from app.services import cart as cart_service
from app.services import catalog as catalog_service
from app.services import orders as order_service
from app.services.errors import ServiceError


def _load_authenticated_user(db: Session) -> User:
    user_id = current_mcp_user_id.get()
    if user_id is None:
        raise ServiceError("UNAUTHORIZED", "Not authenticated.", 401)
    user = db.get(User, user_id)
    if user is None:
        raise ServiceError("UNAUTHORIZED", "Authenticated user not found.", 401)
    return user


def register_tools(mcp: MCPServer) -> None:
    """Register the 8 Twiggy MCP tools, all delegating to the shared service layer."""

    @mcp.tool(
        name="search_restaurants",
        description=(
            "Search open restaurants in the user's city (or specified city) with cuisine, "
            "diet, price, rating, spice, and dish-level delivery ETA filters. Respects user "
            "profile and any chat-level restrictions."
        ),
        structured_output=True,
    )
    def search_restaurants(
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
        diet_override: DietType | None = None,
        extra_allergens: list[str] | None = None,
        limit: int = 10,
    ) -> RestaurantSearchResponse:
        with get_session_factory()() as db:
            try:
                user = _load_authenticated_user(db)
                return catalog_service.search_restaurants(
                    db,
                    user,
                    city=city,
                    cuisine=cuisine,
                    query=query,
                    veg_only=veg_only,
                    jain_only=jain_only,
                    max_price_band=max_price_band,
                    max_dish_price=max_dish_price,
                    min_rating=min_rating,
                    max_eta_minutes=max_eta_minutes,
                    spice_min=spice_min,
                    spice_max=spice_max,
                    open_only=open_only,
                    diet_override=diet_override,
                    extra_allergens=extra_allergens,
                    limit=limit,
                )
            except ServiceError as exc:
                return RestaurantSearchResponse(
                    ok=False,
                    error_code=exc.code,
                    message=exc.message,
                    city=city or "",
                    effective_diet="nonveg",
                    effective_allergens=[],
                    count=0,
                    restaurants=[],
                )

    @mcp.tool(
        name="get_menu",
        description=(
            "Fetch a restaurant's menu with per-dish ETA, spice level, allergens, price, and "
            "safety flags for the current user's diet and allergen restrictions."
        ),
        structured_output=True,
    )
    def get_menu(
        restaurant_id: str,
        query: str | None = None,
        max_price: int | None = None,
        spice_min: int | None = None,
        spice_max: int | None = None,
        max_eta_minutes: int | None = None,
        safe_only: bool = False,
        diet_override: DietType | None = None,
        extra_allergens: list[str] | None = None,
    ) -> MenuResponse:
        with get_session_factory()() as db:
            try:
                user = _load_authenticated_user(db)
                return catalog_service.get_menu(
                    db,
                    user,
                    restaurant_id,
                    query=query,
                    max_price=max_price,
                    spice_min=spice_min,
                    spice_max=spice_max,
                    max_eta_minutes=max_eta_minutes,
                    safe_only=safe_only,
                    diet_override=diet_override,
                    extra_allergens=extra_allergens,
                )
            except ServiceError as exc:
                return MenuResponse(
                    ok=False,
                    error_code=exc.code,
                    message=exc.message,
                )

    @mcp.tool(
        name="add_to_cart",
        description=(
            "Add, update quantity, or remove a dish in the user's cart. Enforces open restaurant, "
            "single-restaurant cart, diet, allergen, and missing-allergen guardrails. Any "
            "diet_override, extra_allergens, or max_budget passed is tightened and persisted on "
            "the cart for all subsequent cart and order calls."
        ),
        structured_output=True,
    )
    def add_to_cart(
        dish_id: str,
        quantity: int = 1,
        mode: CartEditMode = "add",
        replace_cart: bool = False,
        diet_override: DietType | None = None,
        extra_allergens: list[str] | None = None,
        max_budget: int | None = None,
    ) -> CartResponse:
        with get_session_factory()() as db:
            try:
                user = _load_authenticated_user(db)
                summary = cart_service.add_to_cart(
                    db,
                    user,
                    dish_id=dish_id,
                    quantity=quantity,
                    mode=mode,
                    replace_cart=replace_cart,
                    diet_override=diet_override,
                    extra_allergens=extra_allergens,
                    max_budget=max_budget,
                )
                return CartResponse(ok=True, cart=summary)
            except ServiceError as exc:
                return CartResponse(
                    ok=False,
                    error_code=exc.code,
                    message=exc.message,
                    cart=None,
                )

    @mcp.tool(
        name="view_cart",
        description=(
            "View the user's current cart, items, total in rupees, cart ETA (longest prep + "
            "travel), and active diet/allergen/budget restrictions."
        ),
        structured_output=True,
    )
    def view_cart(
        diet_override: DietType | None = None,
        extra_allergens: list[str] | None = None,
        max_budget: int | None = None,
    ) -> CartResponse:
        with get_session_factory()() as db:
            try:
                user = _load_authenticated_user(db)
                summary = cart_service.view_cart(
                    db,
                    user,
                    diet_override=diet_override,
                    extra_allergens=extra_allergens,
                    max_budget=max_budget,
                )
                return CartResponse(ok=True, cart=summary)
            except ServiceError as exc:
                return CartResponse(
                    ok=False,
                    error_code=exc.code,
                    message=exc.message,
                    cart=None,
                )

    @mcp.tool(
        name="preview_order",
        description=(
            "Validate the cart against all guardrails (open restaurant, diet, allergens, budget) "
            "and issue a single-use 5-minute confirmation_id bound to the user, cart hash, and "
            "total. Always show this preview to the user and wait for explicit confirmation "
            "before calling place_order."
        ),
        structured_output=True,
    )
    def preview_order(
        diet_override: DietType | None = None,
        extra_allergens: list[str] | None = None,
        max_budget: int | None = None,
        override_profile_budget: bool = False,
    ) -> PreviewOrderResponse:
        with get_session_factory()() as db:
            try:
                user = _load_authenticated_user(db)
                return order_service.preview_order(
                    db,
                    user,
                    diet_override=diet_override,
                    extra_allergens=extra_allergens,
                    max_budget=max_budget,
                    override_profile_budget=override_profile_budget,
                )
            except ServiceError as exc:
                return PreviewOrderResponse(
                    ok=False,
                    error_code=exc.code,
                    message=exc.message,
                    exceeds_profile_budget=bool(exc.extra.get("exceeds_profile_budget", False)),
                )

    @mcp.tool(
        name="place_order",
        description=(
            "Place an order using a valid, unexpired confirmation_id from preview_order. For "
            "orders above ₹2,000, the first place_order call always fails and returns a new "
            "second_confirmation_id; only a second place_order call with that ID places the order."
        ),
        structured_output=True,
    )
    def place_order(
        confirmation_id: str,
        diet_override: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None,
        extra_allergens: list[str] | None = None,
        max_budget: int | None = None,
        override_profile_budget: bool = False,
    ) -> PlaceOrderResponse:
        with get_session_factory()() as db:
            try:
                user = _load_authenticated_user(db)
                return order_service.place_order(
                    db,
                    user,
                    confirmation_id=confirmation_id,
                    diet_override=diet_override,
                    extra_allergens=extra_allergens,
                    max_budget=max_budget,
                    override_profile_budget=override_profile_budget,
                )
            except ServiceError as exc:
                return PlaceOrderResponse(
                    ok=False,
                    error_code=exc.code,
                    message=exc.message,
                )

    @mcp.tool(
        name="track_order",
        description=(
            "Track an order's live status (PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY "
            "-> DELIVERED or CANCELLED) and timeline."
        ),
        structured_output=True,
    )
    def track_order(order_id: str) -> TrackOrderResponse:
        with get_session_factory()() as db:
            try:
                user = _load_authenticated_user(db)
                summary = order_service.track_order(db, user, order_id)
                return TrackOrderResponse(ok=True, order=summary)
            except ServiceError as exc:
                return TrackOrderResponse(
                    ok=False,
                    error_code=exc.code,
                    message=exc.message,
                )

    @mcp.tool(
        name="cancel_order",
        description="Cancel an order. Only allowed while the order is in PLACED or ACCEPTED state.",
        structured_output=True,
    )
    def cancel_order(order_id: str) -> CancelOrderResponse:
        with get_session_factory()() as db:
            try:
                user = _load_authenticated_user(db)
                summary = order_service.cancel_order(db, user, order_id)
                return CancelOrderResponse(ok=True, order=summary)
            except ServiceError as exc:
                return CancelOrderResponse(
                    ok=False,
                    error_code=exc.code,
                    message=exc.message,
                )
