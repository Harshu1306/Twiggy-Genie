from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.auth import DietType

CartEditMode = Literal["add", "set", "remove"]
OrderStatus = Literal[
    "PLACED",
    "ACCEPTED",
    "PREPARING",
    "OUT_FOR_DELIVERY",
    "DELIVERED",
    "CANCELLED",
]


class MatchedDishOut(BaseModel):
    dish_id: str
    name: str
    price: int
    estimated_eta_minutes: int
    spice_level: int
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool


class RestaurantOut(BaseModel):
    """Restaurant payload intentionally omits `description` so untrusted text never reaches LLMs."""

    id: str
    name: str
    city: str
    cuisine: str
    rating: float
    price_band: int
    is_open: bool
    open_hours: str
    distance_km: float
    estimated_eta_minutes: int
    min_safe_dish_price: int | None = None
    matching_dish_count: int = 0
    matching_dishes: list[MatchedDishOut] = Field(default_factory=list)


class RestaurantSearchResponse(BaseModel):
    ok: bool = True
    error_code: str | None = None
    message: str | None = None
    city: str
    effective_diet: DietType
    effective_allergens: list[str]
    count: int
    restaurants: list[RestaurantOut]


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: Literal["veg", "egg", "nonveg"]
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    price: int
    prep_minutes: int
    estimated_eta_minutes: int
    rating: float
    is_safe_for_user: bool
    blocked_reasons: list[str] = Field(default_factory=list)


class MenuResponse(BaseModel):
    ok: bool = True
    error_code: str | None = None
    message: str | None = None
    restaurant: RestaurantOut | None = None
    effective_diet: DietType | None = None
    effective_allergens: list[str] = Field(default_factory=list)
    dishes: list[DishOut] = Field(default_factory=list)


class CartItemOut(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: int
    line_total: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    prep_minutes: int
    estimated_eta_minutes: int


class CartSummary(BaseModel):
    restaurant_id: str | None = None
    restaurant_name: str | None = None
    restaurant_is_open: bool | None = None
    items: list[CartItemOut] = Field(default_factory=list)
    subtotal_rupees: int = 0
    delivery_fee_rupees: int = 0
    tax_rupees: int = 0
    total_rupees: int = 0
    estimated_eta_minutes: int | None = None
    effective_diet: DietType
    effective_allergens: list[str] = Field(default_factory=list)
    effective_max_budget: int | None = None
    cart_version: int = 1


class AddToCartRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=16)
    quantity: int = Field(default=1, ge=0, le=100)
    mode: CartEditMode = "add"
    replace_cart: bool = False
    diet_override: DietType | None = None
    extra_allergens: list[str] | None = None
    max_budget: int | None = Field(default=None, gt=0)


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(ge=0, le=100)
    diet_override: DietType | None = None
    extra_allergens: list[str] | None = None
    max_budget: int | None = Field(default=None, gt=0)


class CartResponse(BaseModel):
    ok: bool = True
    error_code: str | None = None
    message: str | None = None
    cart: CartSummary | None = None


class PreviewOrderRequest(BaseModel):
    diet_override: DietType | None = None
    extra_allergens: list[str] | None = None
    max_budget: int | None = Field(default=None, gt=0)
    override_profile_budget: bool = False


class PreviewOrderResponse(BaseModel):
    ok: bool = True
    error_code: str | None = None
    message: str | None = None
    confirmation_id: str | None = None
    expires_at: datetime | None = None
    requires_high_value_ack: bool = False
    exceeds_profile_budget: bool = False
    warnings: list[str] = Field(default_factory=list)
    delivery_address: str | None = None
    cart: CartSummary | None = None


class PlaceOrderRequest(BaseModel):
    confirmation_id: str = Field(min_length=1, max_length=128)
    diet_override: DietType | None = None
    extra_allergens: list[str] | None = None
    max_budget: int | None = Field(default=None, gt=0)
    override_profile_budget: bool = False


class OrderItemOut(BaseModel):
    dish_id: str
    dish_name: str
    unit_price: int
    quantity: int
    line_total: int


class OrderTimelineStep(BaseModel):
    status: OrderStatus
    timestamp: datetime
    completed: bool


class OrderSummary(BaseModel):
    id: str
    restaurant_id: str
    restaurant_name: str
    status: OrderStatus
    can_cancel: bool
    items: list[OrderItemOut]
    subtotal_rupees: int
    delivery_fee_rupees: int
    tax_rupees: int
    total_rupees: int
    eta_minutes: int
    delivery_address: str
    placed_at: datetime
    cancelled_at: datetime | None = None
    timeline: list[OrderTimelineStep] = Field(default_factory=list)


class PlaceOrderResponse(BaseModel):
    ok: bool = True
    error_code: str | None = None
    message: str | None = None
    second_confirmation_id: str | None = None
    second_confirmation_expires_at: datetime | None = None
    order: OrderSummary | None = None


class TrackOrderResponse(BaseModel):
    ok: bool = True
    error_code: str | None = None
    message: str | None = None
    order: OrderSummary | None = None


class CancelOrderResponse(BaseModel):
    ok: bool = True
    error_code: str | None = None
    message: str | None = None
    order: OrderSummary | None = None
