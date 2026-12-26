import hashlib
import json
from collections import Counter
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from src.config import settings
from src.models import CartItem, Dish, Order, OrderConfirmation, OrderItem, Restaurant, User
from src.schemas.commerce import (
    CartItemOut,
    CartResponse,
    DishSummary,
    OrderHistoryPageResponse,
    OrderItemOut,
    OrderPreviewResponse,
    OrderResponse,
    RestaurantSummary,
)
from src.services.geo import estimate_eta
from src.services.guardrails import (
    GuardrailViolationError,
    check_allergen_compliance,
    check_diet_compliance,
    check_high_value,
    check_restaurant_open,
    enforce_dish_guardrails,
    sanitize_restaurant_text,
)
from src.services.order_simulator import can_cancel_order, sync_order_status

DEFAULT_DELIVERY_FEE = 40


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _ensure_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _cart_hash(items: list[CartItem]) -> str:
    """Create a deterministic SHA-256 fingerprint of the current cart contents."""
    payload = sorted(
        [{"dish_id": item.dish_id, "quantity": item.quantity} for item in items],
        key=lambda row: row["dish_id"],
    )
    raw = json.dumps(payload, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _build_restaurant_summary(
    user: User,
    restaurant: Restaurant,
    avg_prep_minutes: int = 20,
) -> RestaurantSummary:
    distance_km, _, eta_minutes = estimate_eta(user, restaurant, avg_prep_minutes)
    return RestaurantSummary(
        id=restaurant.id,
        name=restaurant.name,
        city=restaurant.city,
        cuisine=restaurant.cuisine,
        untrusted_description=sanitize_restaurant_text(restaurant.description),
        lat=restaurant.lat,
        lng=restaurant.lng,
        rating=restaurant.rating,
        open_hours=restaurant.open_hours,
        is_open=restaurant.is_open,
        price_band=restaurant.price_band,
        distance_km=distance_km,
        eta_minutes=eta_minutes,
    )


def _build_dish_summary(user: User, dish: Dish) -> DishSummary:
    diet_ok, diet_reason = check_diet_compliance(user, dish)
    allergen_ok, allergen_reason = check_allergen_compliance(user, dish)
    notes = [r for r in (diet_reason, allergen_reason) if r]
    return DishSummary(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,  # type: ignore[arg-type]
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=list(dish.allergens or []),
        price=dish.price,
        prep_minutes=dish.prep_minutes,
        rating=dish.rating,
        diet_safe=diet_ok,
        allergen_safe=allergen_ok,
        safety_note="; ".join(notes) if notes else None,
    )


def _build_order_response(order: Order) -> OrderResponse:
    return OrderResponse(
        id=order.id,
        user_id=order.user_id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name if order.restaurant else order.restaurant_id,
        status=order.status,  # type: ignore[arg-type]
        total_amount=order.total_amount,
        delivery_address=order.delivery_address,
        eta_minutes=order.eta_minutes,
        confirmation_id=order.confirmation_id,
        created_at=_ensure_utc(order.created_at),
        updated_at=_ensure_utc(order.updated_at),
        cancelled_at=_ensure_utc(order.cancelled_at) if order.cancelled_at else None,
        items=[OrderItemOut.model_validate(item) for item in order.items],
    )


def _load_cart_items(db: Session, user: User) -> list[CartItem]:
    stmt = (
        select(CartItem)
        .options(selectinload(CartItem.dish), selectinload(CartItem.restaurant))
        .where(CartItem.user_id == user.id)
        .order_by(CartItem.added_at.asc(), CartItem.id.asc())
    )
    return list(db.scalars(stmt).all())


def _build_cart_response(user: User, items: list[CartItem]) -> CartResponse:
    cart_items_out: list[CartItemOut] = []
    subtotal = 0
    total_items = 0
    restaurant_id: str | None = None
    restaurant_name: str | None = None

    for item in items:
        line_total = item.dish.price * item.quantity
        subtotal += line_total
        total_items += item.quantity
        restaurant_id = item.restaurant_id
        restaurant_name = item.restaurant.name
        cart_items_out.append(
            CartItemOut(
                id=item.id,
                user_id=item.user_id,
                restaurant_id=item.restaurant_id,
                dish_id=item.dish_id,
                dish_name=item.dish.name,
                unit_price=item.dish.price,
                quantity=item.quantity,
                line_total=line_total,
                added_at=_ensure_utc(item.added_at),
            )
        )

    delivery_fee = DEFAULT_DELIVERY_FEE if items else 0
    total_amount = subtotal + delivery_fee
    return CartResponse(
        user_id=user.id,
        restaurant_id=restaurant_id,
        restaurant_name=restaurant_name,
        total_items=total_items,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        total_amount=total_amount,
        requires_high_value_confirm=check_high_value(total_amount),
        items=cart_items_out,
    )


def search_restaurants(
    db: Session,
    user: User,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    max_price: int | None = None,
    min_rating: float | None = None,
    max_eta_minutes: int | None = None,
    min_spice_level: int | None = None,
    max_spice_level: int | None = None,
    open_only: bool = True,
    respect_profile: bool = True,
    limit: int = 20,
) -> list[RestaurantSummary]:
    """Search restaurants with optional dish-level safety, price, spice, and ETA filters."""
    stmt = select(Restaurant).options(selectinload(Restaurant.dishes))

    effective_city = city if city is not None else user.city
    if effective_city:
        stmt = stmt.where(Restaurant.city.ilike(effective_city.strip()))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))

    restaurants = list(db.scalars(stmt).all())
    query_lower = query.strip().lower() if query else None
    results: list[RestaurantSummary] = []

    for restaurant in restaurants:
        matching_dishes: list[Dish] = []
        for dish in restaurant.dishes:
            if respect_profile:
                diet_ok, _ = check_diet_compliance(user, dish)
                allergen_ok, _ = check_allergen_compliance(user, dish)
                if not diet_ok or not allergen_ok:
                    continue
            if max_price is not None and dish.price > max_price:
                continue
            if min_spice_level is not None and dish.spice_level < min_spice_level:
                continue
            if max_spice_level is not None and dish.spice_level > max_spice_level:
                continue
            if query_lower:
                haystack = f"{restaurant.name} {restaurant.cuisine} {dish.name}".lower()
                if query_lower not in haystack:
                    continue
            matching_dishes.append(dish)

        if not matching_dishes:
            continue

        fastest_prep = min(d.prep_minutes for d in matching_dishes)
        summary = _build_restaurant_summary(user, restaurant, avg_prep_minutes=fastest_prep)
        if max_eta_minutes is not None and (summary.eta_minutes or 999) > max_eta_minutes:
            continue
        results.append(summary)

    results.sort(key=lambda r: (-r.rating, r.eta_minutes or 999))
    return results[:limit]


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
) -> tuple[RestaurantSummary, list[DishSummary]]:
    """Return a restaurant summary (sanitized) and its menu with safety annotations."""
    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.id == restaurant_id)
    )
    restaurant = db.scalar(stmt)
    if not restaurant:
        raise LookupError(f"Restaurant '{restaurant_id}' not found.")

    avg_prep = (
        round(sum(d.prep_minutes for d in restaurant.dishes) / len(restaurant.dishes))
        if restaurant.dishes
        else 20
    )
    summary = _build_restaurant_summary(user, restaurant, avg_prep_minutes=avg_prep)
    dishes = [
        _build_dish_summary(user, dish)
        for dish in sorted(restaurant.dishes, key=lambda d: d.id)
    ]
    return summary, dishes


def add_to_cart(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int = 1,
) -> CartResponse:
    """Validate guardrails and add/increment a dish in the user's cart."""
    if quantity < 1:
        raise ValueError("Quantity must be at least 1.")

    stmt = (
        select(Dish)
        .options(selectinload(Dish.restaurant))
        .where(Dish.id == dish_id)
    )
    dish = db.scalar(stmt)
    if not dish:
        raise LookupError(f"Dish '{dish_id}' not found.")

    enforce_dish_guardrails(user, dish.restaurant, dish)

    existing_items = _load_cart_items(db, user)
    if existing_items and existing_items[0].restaurant_id != dish.restaurant_id:
        current_restaurant = existing_items[0].restaurant.name
        raise GuardrailViolationError(
            "DIFFERENT_RESTAURANT",
            (
                f"Your cart already has items from '{current_restaurant}'. "
                "Please clear your cart before adding items from another restaurant."
            ),
        )

    existing_item = next((i for i in existing_items if i.dish_id == dish.id), None)
    if existing_item:
        existing_item.quantity += quantity
        db.add(existing_item)
    else:
        db.add(
            CartItem(
                user_id=user.id,
                restaurant_id=dish.restaurant_id,
                dish_id=dish.id,
                quantity=quantity,
            )
        )

    db.commit()
    return view_cart(db, user)


def view_cart(db: Session, user: User) -> CartResponse:
    """Return the user's current cart with computed totals."""
    items = _load_cart_items(db, user)
    return _build_cart_response(user, items)


def update_cart_item(
    db: Session,
    user: User,
    dish_id: str,
    quantity: int,
) -> CartResponse:
    """Set quantity for a dish in the user's cart (removes item if quantity <= 0)."""
    stmt = select(CartItem).where(
        CartItem.user_id == user.id,
        CartItem.dish_id == dish_id,
    )
    item = db.scalar(stmt)
    if not item:
        raise LookupError(f"Dish '{dish_id}' is not in your cart.")

    if quantity <= 0:
        db.delete(item)
    else:
        item.quantity = quantity
        db.add(item)
    db.commit()
    return view_cart(db, user)


def remove_cart_item(db: Session, user: User, dish_id: str) -> CartResponse:
    """Remove a specific dish from the user's cart."""
    stmt = select(CartItem).where(
        CartItem.user_id == user.id,
        CartItem.dish_id == dish_id,
    )
    item = db.scalar(stmt)
    if not item:
        raise LookupError(f"Dish '{dish_id}' is not in your cart.")

    db.delete(item)
    db.commit()
    return view_cart(db, user)


def clear_cart(db: Session, user: User) -> CartResponse:
    """Remove all items from the user's cart."""
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()
    return view_cart(db, user)


def preview_order(db: Session, user: User) -> OrderPreviewResponse:
    """Re-verify guardrails and issue a single-use 5-minute OrderConfirmation."""
    items = _load_cart_items(db, user)
    if not items:
        raise ValueError("Your cart is empty.")

    restaurant = items[0].restaurant
    for item in items:
        enforce_dish_guardrails(user, restaurant, item.dish)

    cart_summary = _build_cart_response(user, items)
    max_prep = max(item.dish.prep_minutes for item in items)
    _, _, eta_minutes = estimate_eta(user, restaurant, max_prep)

    now = _utcnow()
    expires_at = now + timedelta(minutes=settings.confirmation_ttl_minutes)
    confirmation = OrderConfirmation(
        id=str(uuid4()),
        user_id=user.id,
        cart_snapshot_hash=_cart_hash(items),
        total_amount=cart_summary.total_amount,
        requires_high_value_confirm=cart_summary.requires_high_value_confirm,
        expires_at=expires_at,
        used=False,
        created_at=now,
    )
    db.add(confirmation)
    db.commit()
    db.refresh(confirmation)

    return OrderPreviewResponse(
        confirmation_id=confirmation.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        items=cart_summary.items,
        subtotal=cart_summary.subtotal,
        delivery_fee=cart_summary.delivery_fee,
        total_amount=cart_summary.total_amount,
        eta_minutes=eta_minutes,
        delivery_address=user.address or user.city,
        requires_high_value_confirm=confirmation.requires_high_value_confirm,
        expires_at=_ensure_utc(confirmation.expires_at),
    )


def place_order(
    db: Session,
    user: User,
    confirmation_id: str,
    confirm_high_value: bool = False,
) -> OrderResponse:
    """Validate confirmation token, enforce all guardrails, and atomically place order."""
    confirmation = db.scalar(
        select(OrderConfirmation).where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user.id,
        )
    )
    if not confirmation:
        raise GuardrailViolationError(
            "INVALID_CONFIRMATION",
            "Invalid confirmation_id. Please call preview_order first.",
        )
    if confirmation.used:
        raise GuardrailViolationError(
            "CONFIRMATION_USED",
            "This confirmation_id has already been used. Please preview the order again.",
        )
    if _ensure_utc(confirmation.expires_at) < _utcnow():
        raise GuardrailViolationError(
            "CONFIRMATION_EXPIRED",
            "This confirmation_id has expired. Please preview the order again.",
        )

    items = _load_cart_items(db, user)
    if not items:
        raise ValueError("Your cart is empty.")

    if _cart_hash(items) != confirmation.cart_snapshot_hash:
        raise GuardrailViolationError(
            "CART_CHANGED",
            "Your cart changed after the preview. Please preview the order again.",
        )

    restaurant = items[0].restaurant
    open_ok, open_reason = check_restaurant_open(restaurant)
    if not open_ok:
        raise GuardrailViolationError(
            "RESTAURANT_CLOSED", open_reason or "Restaurant is closed."
        )
    for item in items:
        enforce_dish_guardrails(user, restaurant, item.dish)

    cart_summary = _build_cart_response(user, items)
    if cart_summary.requires_high_value_confirm and not confirm_high_value:
        raise GuardrailViolationError(
            "HIGH_VALUE_CONFIRM_REQUIRED",
            (
                f"Order total is ₹{cart_summary.total_amount}, which exceeds "
                f"₹{settings.high_value_threshold}. Explicit high-value confirmation is required."
            ),
        )

    max_prep = max(item.dish.prep_minutes for item in items)
    _, _, eta_minutes = estimate_eta(user, restaurant, max_prep)
    now = _utcnow()

    order = Order(
        id=f"ORD-{uuid4().hex[:10].upper()}",
        user_id=user.id,
        restaurant_id=restaurant.id,
        status="PLACED",
        total_amount=cart_summary.total_amount,
        delivery_address=user.address or user.city,
        eta_minutes=eta_minutes,
        confirmation_id=confirmation.id,
        created_at=now,
        updated_at=now,
    )
    order.items = [
        OrderItem(
            dish_id=item.dish_id,
            dish_name=item.dish.name,
            unit_price=item.dish.price,
            quantity=item.quantity,
        )
        for item in items
    ]

    confirmation.used = True
    db.add(order)
    db.add(confirmation)
    db.execute(delete(CartItem).where(CartItem.user_id == user.id))
    db.commit()

    saved_order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(Order.id == order.id)
    )
    assert saved_order is not None
    return _build_order_response(saved_order)


def list_orders(db: Session, user: User) -> list[OrderResponse]:
    """Return all orders for the current user, syncing simulated statuses."""
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(Order.user_id == user.id)
        .order_by(Order.created_at.desc())
    )
    orders = list(db.scalars(stmt).all())
    return [_build_order_response(sync_order_status(db, o)) for o in orders]


def _month_bounds(year: int, month: int) -> tuple[datetime, datetime]:
    start = datetime(year, month, 1, tzinfo=timezone.utc)
    if month == 12:
        end = datetime(year + 1, 1, 1, tzinfo=timezone.utc)
    else:
        end = datetime(year, month + 1, 1, tzinfo=timezone.utc)
    return start, end


def list_order_history(
    db: Session,
    user: User,
    month: str | None = None,
) -> OrderHistoryPageResponse:
    """Return orders for a specific YYYY-MM month (default: current month) with older/newer paging."""
    now = _utcnow()
    current_ym = (now.year, now.month)

    if month:
        try:
            parts = month.strip().split("-")
            if len(parts) != 2:
                raise ValueError
            target_year, target_month = int(parts[0]), int(parts[1])
            if not (1 <= target_month <= 12):
                raise ValueError
        except ValueError as exc:
            raise ValueError("month must be in YYYY-MM format.") from exc
    else:
        target_year, target_month = current_ym

    month_start, month_end = _month_bounds(target_year, target_month)
    month_key = f"{target_year:04d}-{target_month:02d}"
    month_label = month_start.strftime("%B %Y")

    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(
            Order.user_id == user.id,
            Order.created_at >= month_start,
            Order.created_at < month_end,
        )
        .order_by(Order.created_at.desc())
    )
    month_orders = list(db.scalars(stmt).all())
    order_responses = [_build_order_response(sync_order_status(db, o)) for o in month_orders]
    total_amount = sum(o.total_amount for o in order_responses if o.status != "CANCELLED")

    # Find the latest month strictly before this month that contains at least one order
    older_dt = db.scalar(
        select(Order.created_at)
        .where(Order.user_id == user.id, Order.created_at < month_start)
        .order_by(Order.created_at.desc())
        .limit(1)
    )
    prev_month: str | None = None
    if older_dt is not None:
        older_utc = _ensure_utc(older_dt)
        prev_month = f"{older_utc.year:04d}-{older_utc.month:02d}"

    # Find the earliest month strictly after this month (up to current month)
    next_month: str | None = None
    if (target_year, target_month) < current_ym:
        newer_dt = db.scalar(
            select(Order.created_at)
            .where(Order.user_id == user.id, Order.created_at >= month_end)
            .order_by(Order.created_at.asc())
            .limit(1)
        )
        if newer_dt is not None:
            newer_utc = _ensure_utc(newer_dt)
            next_ym = min((newer_utc.year, newer_utc.month), current_ym)
            next_month = f"{next_ym[0]:04d}-{next_ym[1]:02d}"
        else:
            next_month = f"{current_ym[0]:04d}-{current_ym[1]:02d}"

    return OrderHistoryPageResponse(
        month=month_key,
        month_label=month_label,
        orders=order_responses,
        total_amount=total_amount,
        total_orders=len(order_responses),
        has_older=prev_month is not None,
        has_newer=next_month is not None,
        prev_month=prev_month,
        next_month=next_month,
    )


def track_order(db: Session, user: User, order_id: str) -> OrderResponse:
    """Fetch a single user order and sync its live simulated status."""
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(Order.id == order_id, Order.user_id == user.id)
    )
    order = db.scalar(stmt)
    if not order:
        raise LookupError(f"Order '{order_id}' not found.")

    sync_order_status(db, order)
    return _build_order_response(order)


def cancel_order(db: Session, user: User, order_id: str) -> OrderResponse:
    """Cancel an order if it has not yet reached OUT_FOR_DELIVERY or DELIVERED."""
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.restaurant))
        .where(Order.id == order_id, Order.user_id == user.id)
    )
    order = db.scalar(stmt)
    if not order:
        raise LookupError(f"Order '{order_id}' not found.")

    sync_order_status(db, order)
    if not can_cancel_order(order):
        raise GuardrailViolationError(
            "CANNOT_CANCEL",
            f"Order '{order_id}' is already {order.status} and cannot be cancelled.",
        )

    now = _utcnow()
    order.status = "CANCELLED"
    order.cancelled_at = now
    order.updated_at = now
    db.add(order)
    db.commit()
    db.refresh(order)
    return _build_order_response(order)


def get_usual_order(db: Session, user: User) -> dict[str, object] | None:
    """Summarize the user's most frequently ordered restaurant and dishes (G2)."""
    orders = list_orders(db, user)
    completed = [o for o in orders if o.status != "CANCELLED"]
    if not completed:
        return None

    restaurant_counts = Counter(o.restaurant_id for o in completed)
    top_restaurant_id, order_count = restaurant_counts.most_common(1)[0]

    dish_counts: Counter[str] = Counter()
    dish_names: dict[str, str] = {}
    for order in completed:
        for item in order.items:
            dish_counts[item.dish_id] += item.quantity
            dish_names[item.dish_id] = item.dish_name

    top_dishes = [
        {"dish_id": dish_id, "name": dish_names[dish_id], "times_ordered": count}
        for dish_id, count in dish_counts.most_common(3)
    ]
    return {
        "favorite_restaurant_id": top_restaurant_id,
        "total_orders": len(completed),
        "favorite_restaurant_orders": order_count,
        "top_dishes": top_dishes,
    }
