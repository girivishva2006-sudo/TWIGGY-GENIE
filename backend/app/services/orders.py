import hashlib
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload, load_only

from ..models.commerce import Cart, Confirmation, Dish, Order, OrderItem, Restaurant, StatusEvent
from ..models.user import User
from ..schemas.commerce import (
    Confirm, Delivery, OrderView, Placement, Preview, PreviewRequest, RestaurantData,
)
from .cart import basket, ensure_open, invalidate, lock_owner
from .catalog import CommerceError, city_key, delivery_address, require_safe, travel_minutes


def now():
    return datetime.now(UTC)


def utc(value):
    # SQLite strips timezone information from UTC timestamps.
    return value.astimezone(UTC) if value.tzinfo else value.replace(tzinfo=UTC)


def _quote(db, user, address_id, max_total):
    address = delivery_address(db, user, address_id)
    cart = db.get(Cart, user.id)
    if not cart or not cart.items:
        raise CommerceError("empty_cart", "Add items before previewing")
    ids = [i.dish_id for i in cart.items]
    # Shared catalog locks prevent concurrent price or availability changes.
    restaurant = db.get(Restaurant, cart.items[0].dish.restaurant_id,
                        populate_existing=True, with_for_update={"read": True})
    ensure_open(restaurant)
    if city_key(restaurant.city) != city_key(address.city):
        raise CommerceError("city_mismatch", "Choose an address in the restaurant city")
    dishes = db.scalars(select(Dish).where(Dish.id.in_(ids)).order_by(Dish.id)
                        .with_for_update(read=True).execution_options(populate_existing=True)).all()
    for dish in dishes:
        require_safe(dish, user)
        if dish.restaurant_id != restaurant.id:
            raise CommerceError("mixed_cart", "Clear cart and select one restaurant")
    summary = basket(cart)
    if max_total is not None and summary.total > max_total:
        raise CommerceError("maximum_exceeded", "Reduce cart total to the task maximum")
    warnings = []
    if user.budget and summary.total > user.budget:
        warnings.append(f"Total exceeds profile budget of INR {user.budget}; explicit override required")
    quote = dict(**summary.model_dump(mode="json"), warnings=warnings, max_total=max_total,
                 delivery=Delivery.model_validate(address).model_dump(mode="json"),
                 restaurant=RestaurantData.model_validate(restaurant).model_dump(),
                 eta_minutes=max(d.prep_minutes for d in dishes) + travel_minutes(restaurant, address))
    bound = [str(user.id), user.diet, user.allergens, user.city, user.budget, quote]
    fingerprint = hashlib.sha256(json.dumps(bound, sort_keys=True).encode()).hexdigest()
    return cart, quote, fingerprint


def _issue(db, user, quote, fingerprint, expiry, high_verified=False):
    invalidate(db, user.id)
    confirmation = Confirmation(
        user_id=user.id, address_id=UUID(quote["delivery"]["id"]), fingerprint=fingerprint,
        max_total=quote["max_total"], expires_at=expiry, high_verified=high_verified,
    )
    db.add(confirmation)
    db.flush()
    result = Preview(**quote, confirmation_id=confirmation.id, expires_at=expiry,
                     requires_high_confirmation=quote["total"] > 2000 and not high_verified)
    db.commit()
    return result


def preview_order(db: Session, user: User, data: PreviewRequest, *, validate=None):
    user = lock_owner(db, user.id)
    cart, quote, fingerprint = _quote(db, user, data.address_id, data.max_total)
    if validate:
        validate(db, cart, quote["eta_minutes"])
    return _issue(db, user, quote, fingerprint, now() + timedelta(minutes=5))


def _verified(db, user, data, *, validate=None):
    user = lock_owner(db, user.id)
    token = db.scalar(select(Confirmation).where(
        Confirmation.id == data.confirmation_id, Confirmation.user_id == user.id,
        Confirmation.active.is_(True),
    ).with_for_update())
    if not token or not token.address_id:
        raise CommerceError("invalid_confirmation", "Request a new preview")
    try:
        cart, quote, fingerprint = _quote(db, user, token.address_id, token.max_total)
        if utc(token.expires_at) <= now():
            raise CommerceError("expired_confirmation", "Request a new preview")
        if token.fingerprint != fingerprint:
            raise CommerceError("changed_order", "Review changed prices or details in a new preview")
        if validate:
            validate(db, cart, quote["eta_minutes"])
    except CommerceError:
        # Under the owner and confirmation locks, retire an observed stale quote
        # permanently. No cart writes have occurred. A restored price cannot revive it.
        token.active = False
        db.commit()
        raise
    return token, cart, quote


def check_preview(db: Session, user: User, data: Confirm, *, validate):
    """Revalidate a pending decision without rotating or consuming its confirmation."""
    _verified(db, user, data, validate=validate)


def confirm_high_value(db: Session, user: User, data: Confirm):
    token, _, quote = _verified(db, user, data)
    if token.high_verified or quote["total"] <= 2000:
        raise CommerceError("not_required", "No extra confirmation needed")
    return _issue(db, user, quote, token.fingerprint, utc(token.expires_at), high_verified=True)


def place_order(db: Session, user: User, data: Placement, *, validate=None):
    token, cart, quote = _verified(db, user, data, validate=validate)
    if quote["total"] > 2000 and not token.high_verified:
        raise CommerceError("high_value", "Complete the high-value confirmation first")
    if quote["warnings"] and not data.override_budget:
        raise CommerceError("budget_override", "Reduce total or explicitly override profile budget")
    placed = now()
    if placed >= utc(token.expires_at):
        raise CommerceError("expired_confirmation", "Request a new preview")
    order = Order(
        user_id=user.id, confirmation_id=token.id, restaurant_id=quote["restaurant_id"],
        restaurant_name=quote["restaurant"]["name"], delivery=quote["delivery"],
        total=quote["total"], eta_minutes=quote["eta_minutes"], created_at=placed,
        items=[OrderItem(**line) for line in quote["items"]],
        history=[StatusEvent(status="PLACED", sequence=0, at=placed)],
    )
    db.add(order)
    cart.items.clear()
    cart.updated_at = placed
    invalidate(db, user.id)
    db.flush()
    result = _view(order)
    db.commit()
    return result


def _view(order):
    result = OrderView.model_validate(order)
    for event in result.history:
        event.at = utc(event.at)
    return result


def _advance(order, instant):
    if order.history[-1].status in ("CANCELLED", "DELIVERED"):
        return
    minutes = order.eta_minutes
    stages = [(1, "ACCEPTED"), (3, "PREPARING"),
              (max(4, minutes - 5), "OUT_FOR_DELIVERY"), (minutes, "DELIVERED")]
    for sequence, (offset, status) in enumerate(stages, 1):
        at = utc(order.created_at) + timedelta(minutes=offset)
        if at <= instant and sequence >= len(order.history):
            order.history.append(StatusEvent(status=status, sequence=sequence, at=at))


def _owned(db, user, order_id=None):
    lock_owner(db, user.id)
    query = select(Order).where(Order.user_id == user.id).options(
        selectinload(Order.items), selectinload(Order.history)
    ).order_by(Order.created_at.desc(), Order.id)
    if order_id is not None:
        query = query.where(Order.id == order_id)
    orders = db.scalars(query).all()
    if order_id is not None and not orders:
        raise CommerceError("order_missing", "Order not found", 404)
    return orders


def list_orders(db: Session, user: User):
    orders = _owned(db, user)
    instant = now()
    for order in orders:
        _advance(order, instant)
    result = [_view(order) for order in orders]
    db.commit()
    return result


def tracking_snapshot(db: Session, user: User):
    """Advance active orders and return minimal owner-scoped status data."""
    lock_owner(db, user.id)

    terminal = select(StatusEvent.order_id).where(
        StatusEvent.status.in_(("DELIVERED", "CANCELLED"))
    )

    active = db.scalars(
        select(Order).where(
            Order.user_id == user.id,
            Order.id.not_in(terminal),
        ).options(
            load_only(Order.id, Order.created_at, Order.eta_minutes),
            selectinload(Order.history),
        )
    ).all()

    instant = now()
    for order in active:
        _advance(order, instant)

    db.flush()

    latest = (
        select(StatusEvent.status)
        .where(StatusEvent.order_id == Order.id)
        .order_by(StatusEvent.sequence.desc())
        .limit(1)
        .correlate(Order)
        .scalar_subquery()
    )

    rows = db.execute(
        select(Order.id, latest.label("status"))
        .where(Order.user_id == user.id)
        .order_by(Order.created_at.desc(), Order.id)
    ).all()

    result = [
        {"order_id": str(order_id), "status": status}
        for order_id, status in rows
    ]

    db.commit()
    return result


def track_order(db: Session, user: User, order_id: UUID, *, cancel=False):
    order = _owned(db, user, order_id)[0]
    instant = now()
    _advance(order, instant)
    if cancel:
        if order.history[-1].status not in ("PLACED", "ACCEPTED"):
            db.commit()  # Persist elapsed stages even if cancellation is too late.
            raise CommerceError("cannot_cancel", "Only placed or accepted orders can be cancelled")
        order.history.append(StatusEvent(status="CANCELLED", sequence=len(order.history), at=instant))
    result = _view(order)
    db.commit()
    return result


def cancel_order(db: Session, user: User, order_id: UUID):
    return track_order(db, user, order_id, cancel=True)
