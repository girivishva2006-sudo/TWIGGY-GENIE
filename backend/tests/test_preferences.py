"""G2: personalized recommendations from delivered orders."""
from datetime import timedelta

import pytest
from sqlalchemy.orm import Session

from backend.app.models.commerce import Dish, Restaurant
from .test_agent import agent, catalog
from .test_commerce import (
    shop, data, auth, add, preview, key, CART, ORDERS, PLACE,
)


def place(shop, dish="D0001", delivered=True):
    assert add(shop, dish).is_success
    response = shop.post(PLACE, json=key(preview(shop)))
    assert response.status_code == 201, response.text
    order = response.json()

    if delivered:
        shop.clock[0] += timedelta(minutes=order["eta_minutes"] + 1)
        tracked = shop.get(ORDERS + "/" + order["id"]).json()
        assert tracked["status"] == "DELIVERED"

    return order


def ask(shop, message="Order my usual", headers=None):
    response = shop.post(
        "/api/agent/chat",
        headers=headers,
        json={"message": message},
    )
    assert response.status_code == 200, response.text
    result = response.json()
    assert result["provider_requests"] == 0
    assert result["error"] is None
    return result["response"]


def test_no_history(shop, agent):
    assert "don't have any delivered orders" in ask(shop)


def test_frequency_and_recency(shop, agent):
    place(shop, "D0001")
    place(shop, "D0002")
    assert "D0002" in ask(shop)

    place(shop, "D0001")
    result = ask(shop)
    assert "D0001" in result
    assert "2 delivered order(s)" in result

    assert shop.get(CART).json()["items"] == []
    assert len(shop.get(ORDERS).json()) == 3


def test_restaurant_specific_and_user_isolation(shop, agent, engine):
    place(shop)

    with Session(engine) as db:
        name = db.get(Restaurant, "R001").name

    assert "D0001" in ask(shop, "My usual from " + name)
    assert "None of your previous dishes" in ask(
        shop, "My usual from Unknown Restaurant"
    )
    assert "don't have any delivered orders" in ask(
        shop, headers=auth(shop)
    )


def test_cancelled_and_pending_excluded(shop, agent):
    cancelled = place(shop, delivered=False)
    assert shop.post(
        ORDERS + "/" + cancelled["id"] + "/cancel"
    ).is_success

    place(shop, delivered=False)
    assert "don't have any delivered orders" in ask(shop)


@pytest.mark.parametrize("restriction", [
    "budget", "allergen", "diet", "closed", "city", "price",
])
def test_current_restrictions(shop, agent, engine, restriction):
    place(shop)

    if restriction == "budget":
        assert shop.patch("/api/profile", json={"budget": 100}).is_success
    elif restriction == "city":
        assert shop.patch("/api/profile", json={"city": "Chennai"}).is_success
    else:
        with Session(engine) as db, db.begin():
            dish = db.get(Dish, "D0001")
            if restriction == "allergen":
                dish.allergens = ["peanut"]
            elif restriction == "diet":
                dish.veg_type = "nonveg"
            elif restriction == "closed":
                db.get(Restaurant, "R001").is_open = False
            elif restriction == "price":
                dish.price = 1000

        if restriction == "allergen":
            assert shop.patch(
                "/api/profile", json={"allergens": ["peanut"]}
            ).is_success
        elif restriction == "diet":
            assert shop.patch(
                "/api/profile", json={"diet": "veg"}
            ).is_success
        elif restriction == "price":
            assert shop.patch(
                "/api/profile", json={"budget": 500}
            ).is_success

    assert "None of your previous dishes" in ask(shop)
    assert shop.get(CART).json()["items"] == []


def test_current_price_and_remaining_budget(shop, agent, engine):
    place(shop)

    with Session(engine) as db, db.begin():
        db.get(Dish, "D0001").price = 400

    assert "Current price: INR 400" in ask(shop)
    assert shop.patch("/api/profile", json={"budget": 500}).is_success
    assert add(shop).is_success

    before = shop.get(CART).json()
    assert "None of your previous dishes" in ask(shop)
    assert shop.get(CART).json() == before
