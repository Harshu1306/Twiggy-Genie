import asyncio
import json
import os
import time

from fastapi import APIRouter, Depends, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.db import get_db, get_session_factory
from app.models import User
from app.schemas.commerce import (
    CancelOrderResponse,
    OrderSummary,
    PlaceOrderRequest,
    PlaceOrderResponse,
    PreviewOrderRequest,
    PreviewOrderResponse,
    TrackOrderResponse,
)
from app.services import orders as order_service

router = APIRouter(tags=["orders"])


@router.post("/api/orders/preview", response_model=PreviewOrderResponse)
def preview_order_endpoint(
    payload: PreviewOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PreviewOrderResponse:
    return order_service.preview_order(
        db,
        current_user,
        diet_override=payload.diet_override,
        extra_allergens=payload.extra_allergens,
        max_budget=payload.max_budget,
        override_profile_budget=payload.override_profile_budget,
    )


@router.post("/api/orders", response_model=PlaceOrderResponse)
def place_order_endpoint(
    payload: PlaceOrderRequest,
    response: Response,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> PlaceOrderResponse:
    result = order_service.place_order(
        db,
        current_user,
        confirmation_id=payload.confirmation_id,
        diet_override=payload.diet_override,
        extra_allergens=payload.extra_allergens,
        max_budget=payload.max_budget,
        override_profile_budget=payload.override_profile_budget,
    )
    if not result.ok:
        response.status_code = status.HTTP_409_CONFLICT
    else:
        response.status_code = status.HTTP_201_CREATED
    return result


@router.get("/api/orders", response_model=list[OrderSummary])
def list_orders_endpoint(
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderSummary]:
    return order_service.list_orders(db, current_user, limit=limit)


@router.get("/api/orders/{order_id}", response_model=TrackOrderResponse)
def track_order_endpoint(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TrackOrderResponse:
    summary = order_service.track_order(db, current_user, order_id)
    return TrackOrderResponse(ok=True, order=summary)


@router.post("/api/orders/{order_id}/cancel", response_model=CancelOrderResponse)
def cancel_order_endpoint(
    order_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CancelOrderResponse:
    summary = order_service.cancel_order(db, current_user, order_id)
    return CancelOrderResponse(ok=True, order=summary)


@router.get("/api/orders/{order_id}/events")
async def order_events_sse(
    order_id: str,
    poll_interval: float = Query(default=1.0, ge=0.1, le=10.0),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> StreamingResponse:
    """Server-Sent Events stream pushing live order lifecycle transitions."""
    # Verify existence & ownership before starting stream.
    initial = order_service.track_order(db, current_user, order_id)
    user_id = current_user.id

    async def event_stream():
        last_status: str | None = None
        current = initial
        started = time.monotonic()
        last_emit = started
        # Close cleanly before Vercel Hobby's 300s hard cap so clients reconnect seamlessly.
        max_stream_sec = 240.0 if os.environ.get("VERCEL") == "1" else None
        while True:
            now = time.monotonic()
            if current.status != last_status:
                payload = json.dumps(current.model_dump(mode="json"))
                yield f"event: order_status\ndata: {payload}\n\n"
                last_status = current.status
                last_emit = now
            elif now - last_emit >= 15.0:
                yield ": keepalive\n\n"
                last_emit = now
            if current.status in ("DELIVERED", "CANCELLED"):
                break
            if max_stream_sec is not None and (now - started) >= max_stream_sec:
                break
            await asyncio.sleep(poll_interval)
            with get_session_factory()() as poll_db:
                fresh_user = poll_db.get(User, user_id)
                if fresh_user is None:
                    break
                current = order_service.track_order(poll_db, fresh_user, order_id)

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )
