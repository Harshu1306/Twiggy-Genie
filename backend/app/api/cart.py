from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db import get_db
from app.models import User
from app.schemas.auth import DietType
from app.schemas.commerce import (
    AddToCartRequest,
    CartResponse,
    UpdateCartItemRequest,
)
from app.services import cart as cart_service

router = APIRouter(tags=["cart"])


@router.get("/api/cart", response_model=CartResponse)
def view_cart_endpoint(
    diet_override: DietType | None = None,
    extra_allergens: list[str] | None = Query(default=None),
    max_budget: int | None = Query(default=None, gt=0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    summary = cart_service.view_cart(
        db,
        current_user,
        diet_override=diet_override,
        extra_allergens=extra_allergens,
        max_budget=max_budget,
    )
    return CartResponse(ok=True, cart=summary)


@router.post("/api/cart/items", response_model=CartResponse)
def add_to_cart_endpoint(
    payload: AddToCartRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    summary = cart_service.add_to_cart(
        db,
        current_user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        mode=payload.mode,
        replace_cart=payload.replace_cart,
        diet_override=payload.diet_override,
        extra_allergens=payload.extra_allergens,
        max_budget=payload.max_budget,
    )
    return CartResponse(ok=True, cart=summary)


@router.patch("/api/cart/items/{dish_id}", response_model=CartResponse)
def update_cart_item_endpoint(
    dish_id: str,
    payload: UpdateCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    summary = cart_service.add_to_cart(
        db,
        current_user,
        dish_id=dish_id,
        quantity=payload.quantity,
        mode="set",
        diet_override=payload.diet_override,
        extra_allergens=payload.extra_allergens,
        max_budget=payload.max_budget,
    )
    return CartResponse(ok=True, cart=summary)


@router.delete("/api/cart", response_model=CartResponse)
def clear_cart_endpoint(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartResponse:
    summary = cart_service.clear_cart(db, current_user)
    return CartResponse(ok=True, cart=summary)
