from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, HTTPException

from ..schemas.commerce import (
    Add, Basket, Change, Confirm, DishID, Filters, MenuItem, OrderView,
    Placement, Preview, PreviewRequest, RestaurantID, RestaurantResult,
)
from ..services import cart, catalog, orders
from .accounts import DB, Current, Bearer
from .order_stream import order_stream
from sqlalchemy.orm import sessionmaker

router = APIRouter(prefix="/api", tags=["commerce"])
Search = Annotated[Filters, Query()]


@router.get("/restaurants", response_model=list[RestaurantResult])
def restaurants(db: DB, user: Current, filters: Search):
    return catalog.search_restaurants(db, user, filters)


@router.get("/restaurants/{restaurant_id}/menu", response_model=list[MenuItem])
def menu(db: DB, user: Current, restaurant_id: RestaurantID, filters: Search):
    return catalog.get_menu(db, user, restaurant_id, filters)


@router.get("/cart", response_model=Basket)
def view(db: DB, user: Current):
    return cart.view_cart(db, user)


@router.post("/cart/items", response_model=Basket)
def add(db: DB, user: Current, data: Add):
    return cart.add_item(db, user, data)


@router.patch("/cart/items/{dish_id}", response_model=Basket)
def change(db: DB, user: Current, dish_id: DishID, data: Change):
    return cart.change_item(db, user, dish_id, data)


@router.delete("/cart/items/{dish_id}", response_model=Basket)
def remove(db: DB, user: Current, dish_id: DishID):
    return cart.change_item(db, user, dish_id, None)


@router.delete("/cart", response_model=Basket)
def clear(db: DB, user: Current):
    return cart.clear_cart(db, user)


@router.post("/orders/preview", response_model=Preview)
def preview(db: DB, user: Current, data: PreviewRequest):
    return orders.preview_order(db, user, data)


@router.post("/orders/confirm-high-value", response_model=Preview)
def high_value(db: DB, user: Current, data: Confirm):
    return orders.confirm_high_value(db, user, data)


@router.post("/orders/place", response_model=OrderView, status_code=201)
def place(db: DB, user: Current, data: Placement):
    return orders.place_order(db, user, data)


@router.get("/orders", response_model=list[OrderView])
def history(db: DB, user: Current):
    return orders.list_orders(db, user)


@router.get("/orders/stream",
            responses={200: {"content": {"text/event-stream": {}}}})
def live_orders(db: DB, user: Current, bearer: Bearer):
    if bearer is None:
        raise HTTPException(401, "Invalid credentials")

    owner = user.id
    factory = sessionmaker(bind=db.get_bind(), expire_on_commit=False)
    db.close()
    return order_stream(factory, owner, bearer.credentials)


@router.get("/orders/{order_id}", response_model=OrderView)
def track(db: DB, user: Current, order_id: UUID):
    return orders.track_order(db, user, order_id)


@router.post("/orders/{order_id}/cancel", response_model=OrderView)
def cancel(db: DB, user: Current, order_id: UUID):
    return orders.cancel_order(db, user, order_id)
