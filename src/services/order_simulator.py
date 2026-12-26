import asyncio
from collections.abc import AsyncGenerator
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from src.models import Order
from src.schemas.commerce import OrderStatusEvent

# Elapsed seconds thresholds from created_at
STATUS_TIMELINE: list[tuple[int, str]] = [
    (0, "PLACED"),
    (20, "ACCEPTED"),
    (40, "PREPARING"),
    (60, "OUT_FOR_DELIVERY"),
    (90, "DELIVERED"),
]

CANCELLABLE_STATUSES = {"PLACED", "ACCEPTED", "PREPARING"}


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_order_status(order: Order, now: datetime | None = None) -> str:
    """Compute current simulated order status from elapsed time since creation."""
    if order.status == "CANCELLED":
        return "CANCELLED"
    if order.status == "DELIVERED":
        return "DELIVERED"

    current_time = _ensure_utc(now or datetime.now(timezone.utc))
    created_at = _ensure_utc(order.created_at)
    elapsed_seconds = max(0.0, (current_time - created_at).total_seconds())

    computed = "PLACED"
    for threshold, status in STATUS_TIMELINE:
        if elapsed_seconds >= threshold:
            computed = status
    return computed


def sync_order_status(db: Session, order: Order) -> Order:
    """Lazily persist any elapsed-time status transition for an order."""
    new_status = compute_order_status(order)
    if new_status != order.status:
        order.status = new_status
        order.updated_at = datetime.now(timezone.utc)
        db.add(order)
        db.commit()
        db.refresh(order)
    return order


def can_cancel_order(order: Order) -> bool:
    """Orders can only be cancelled before OUT_FOR_DELIVERY / DELIVERED / CANCELLED."""
    current_status = compute_order_status(order)
    return current_status in CANCELLABLE_STATUSES


async def stream_order_status(
    db: Session,
    order: Order,
    poll_interval_seconds: float = 2.0,
) -> AsyncGenerator[OrderStatusEvent, None]:
    """Async generator yielding live status updates until DELIVERED or CANCELLED."""
    last_status: str | None = None

    while True:
        db.refresh(order)
        sync_order_status(db, order)

        if order.status != last_status:
            last_status = order.status
            yield OrderStatusEvent(
                order_id=order.id,
                status=order.status,  # type: ignore[arg-type]
                eta_minutes=order.eta_minutes,
                updated_at=_ensure_utc(order.updated_at),
            )

        if order.status in {"DELIVERED", "CANCELLED"}:
            break

        await asyncio.sleep(poll_interval_seconds)
