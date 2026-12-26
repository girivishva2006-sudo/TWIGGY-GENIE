from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from ..models.commerce import Cart, CartItem, Confirmation, Dish, Restaurant
from ..models.user import User
from ..schemas.commerce import Add, Basket, Change, Line
from .catalog import CommerceError, require_safe


def lock_owner(db: Session, user_id: UUID) -> User:
    # FOR NO KEY UPDATE serializes owner writes without blocking foreign-key KEY SHARE locks.
    return db.get(User, user_id, with_for_update={"key_share": True}, populate_existing=True)


def invalidate(db: Session, user_id: UUID):
    db.execute(update(Confirmation).where(
        Confirmation.user_id == user_id, Confirmation.active.is_(True)
    ).values(active=False))


def basket(cart: Cart | None) -> Basket:
    rows = cart.items if cart else []
    lines = [Line(dish_id=i.dish_id, price=i.dish.price, name=i.dish.name, quantity=i.quantity)
             for i in sorted(rows, key=lambda row: row.dish_id)]
    total = sum(line.price * line.quantity for line in lines)
    return Basket(items=lines, subtotal=total, total=total,
                  restaurant_id=rows[0].dish.restaurant_id if rows else None)


def view_cart(db: Session, user: User):
    return basket(db.get(Cart, user.id))


def ensure_open(restaurant: Restaurant):
    if not restaurant.is_open:
        raise CommerceError("closed", "Restaurant closed; choose another restaurant")


def _check_existing(cart: Cart, user: User):
    # A profile change can make an untouched line unsafe. Removal must still work.
    for line in cart.items:
        require_safe(line.dish, user)


def _save(db, cart, validate=None):
    if validate:
        with db.no_autoflush:
            validate(db, cart)
    cart.updated_at = func.now()
    invalidate(db, cart.user_id)
    result = basket(cart)
    db.commit()
    return result


def add_item(db: Session, user: User, data: Add, *, validate=None, replace_id=None):
    user = lock_owner(db, user.id)
    dish = db.get(Dish, data.dish_id)
    if not dish:
        raise CommerceError("dish_missing", "Dish not found", 404)
    ensure_open(db.get(Restaurant, dish.restaurant_id))
    require_safe(dish, user)
    cart = db.get(Cart, user.id)
    if not cart:
        cart = Cart(user_id=user.id)
        db.add(cart)
    if replace_id:
        old = next((i for i in cart.items if i.dish_id == replace_id), None)
        if (not old or old.quantity != data.quantity or old.dish.restaurant_id != dish.restaurant_id
                or old.dish.spice_level <= dish.spice_level):
            raise CommerceError("cart_changed", "Check the current cart and select a milder dish")
        cart.items.remove(old)
    _check_existing(cart, user)
    if cart.items and cart.items[0].dish.restaurant_id != dish.restaurant_id:
        raise CommerceError("restaurant_conflict", "Clear your cart before switching restaurants")
    item = next((i for i in cart.items if i.dish_id == dish.id), None)
    if item:
        if item.quantity + data.quantity > 50:
            raise CommerceError("quantity_limit", "Maximum 50 per dish", 422)
        item.quantity += data.quantity
    else:
        cart.items.append(CartItem(dish_id=dish.id, dish=dish, quantity=data.quantity))
    return _save(db, cart, validate)


def change_item(db: Session, user: User, dish_id: str, data: Change | None, *, validate=None):
    user = lock_owner(db, user.id)
    cart = db.get(Cart, user.id)
    item = next((i for i in cart.items if i.dish_id == dish_id), None) if cart else None
    if not item:
        raise CommerceError("item_missing", "Dish not in your cart", 404)
    if data is None:
        cart.items.remove(item)
    else:
        ensure_open(db.get(Restaurant, item.dish.restaurant_id))
        _check_existing(cart, user)
        item.quantity = data.quantity
    return _save(db, cart, validate)


def clear_cart(db: Session, user: User, *, validate=None):
    lock_owner(db, user.id)
    cart = db.get(Cart, user.id)
    if not cart:
        return basket(None)
    cart.items.clear()
    return _save(db, cart, validate)
