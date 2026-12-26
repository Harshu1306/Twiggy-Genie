from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db import get_db
from app.models import User
from app.schemas.auth import DietType
from app.schemas.commerce import MenuResponse, RestaurantSearchResponse
from app.services import catalog as catalog_service

router = APIRouter(tags=["catalog"])


@router.get("/api/restaurants", response_model=RestaurantSearchResponse)
def search_restaurants_endpoint(
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg_only: bool | None = None,
    jain_only: bool | None = None,
    max_price_band: int | None = Query(default=None, ge=1, le=4),
    max_dish_price: int | None = Query(default=None, gt=0),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    spice_min: int | None = Query(default=None, ge=0, le=5),
    spice_max: int | None = Query(default=None, ge=0, le=5),
    open_only: bool = True,
    diet_override: DietType | None = None,
    extra_allergens: list[str] | None = Query(default=None),
    limit: int = Query(default=10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RestaurantSearchResponse:
    return catalog_service.search_restaurants(
        db,
        current_user,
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


@router.get("/api/restaurants/{restaurant_id}/menu", response_model=MenuResponse)
def get_menu_endpoint(
    restaurant_id: str,
    query: str | None = None,
    max_price: int | None = Query(default=None, gt=0),
    spice_min: int | None = Query(default=None, ge=0, le=5),
    spice_max: int | None = Query(default=None, ge=0, le=5),
    max_eta_minutes: int | None = Query(default=None, gt=0),
    safe_only: bool = False,
    diet_override: DietType | None = None,
    extra_allergens: list[str] | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MenuResponse:
    return catalog_service.get_menu(
        db,
        current_user,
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
