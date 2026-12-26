"""Owner-scoped recommendations derived from delivered orders."""
from sqlalchemy import func, select

from ..models.commerce import Order, OrderItem, Restaurant, StatusEvent
from ..schemas.commerce import Filters
from ..services import catalog
from .memory import visible
from .policy import tighter


def recommend_usual(db, user, policy, restaurant_name=None):
    hard = policy.memory.hard
    city = hard.city or catalog.city_key(user.city)

    query = (
        select(
            OrderItem.dish_id,
            Order.restaurant_id,
            func.count(Order.id).label("frequency"),
            func.max(Order.created_at).label("latest"),
        )
        .join(Order, Order.id == OrderItem.order_id)
        .join(StatusEvent, StatusEvent.order_id == Order.id)
        .where(
            Order.user_id == user.id,
            StatusEvent.status == "DELIVERED",
        )
        .group_by(OrderItem.dish_id, Order.restaurant_id)
        .order_by(
            func.count(Order.id).desc(),
            func.max(Order.created_at).desc(),
            OrderItem.dish_id,
        )
    )
    rows = db.execute(query).all()

    if not rows:
        return "I don't have any delivered orders to learn your usual preferences from yet."

    cap = tighter(user.budget, hard.max_total)
    remaining = None if cap is None else cap - policy.current.total

    if remaining is not None and remaining <= 0:
        return "Your current cart has reached your budget. Review it before adding another dish."

    filters = policy.filters(Filters(
        city=city,
        is_open=True,
        max_price=remaining,
    ))

    menus = {}
    for dish_id, restaurant_id, frequency, latest in rows:
        restaurant = db.get(Restaurant, restaurant_id)
        if not restaurant:
            continue
        if restaurant_name and restaurant.name.casefold() != restaurant_name:
            continue
        if policy.current.restaurant_id and policy.current.restaurant_id != restaurant_id:
            continue

        if restaurant_id not in menus:
            menus[restaurant_id] = {
                dish.id: dish for dish in catalog.get_menu(
                    db, user, restaurant_id, filters,
                    max_spice=hard.max_spice,
                )
            }

        dish = menus[restaurant_id].get(dish_id)
        if dish is None:
            continue

        quantity = next(
            (item.quantity for item in policy.current.items
             if item.dish_id == dish_id), 0
        )
        if quantity >= 50:
            continue

        return (
            f"Based on your delivered orders, I suggest "
            f"{visible(dish.name)} ({dish.id}) from "
            f"{visible(restaurant.name)}. "
            f"You ordered it in {frequency} delivered order(s). "
            f"Current price: INR {dish.price}. "
            f"To add one, say Add {dish.id}."
        )

    return (
        "None of your previous dishes currently match your "
        "restrictions, budget, delivery city or cart. "
        "I can help you explore another menu."
    )
