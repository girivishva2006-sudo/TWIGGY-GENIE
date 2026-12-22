from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from backend.app.models.commerce import Dish, Order, Restaurant, StatusEvent
from backend.app.services import orders
from scripts.seed import load_data, seed

CART = "/api/cart"
ITEM = CART + "/items"
ORDERS = "/api/orders"
PREVIEW = ORDERS + "/preview"
PLACE = ORDERS + "/place"
HIGH = ORDERS + "/confirm-high-value"


@pytest.fixture(scope="module")
def data():
    return load_data(Path("data"))


@pytest.fixture
def shop(client, engine, data, monkeypatch):
    with Session(engine) as db, db.begin():
        seed(db, data)
    instant = datetime(2026, 1, 1, tzinfo=UTC)
    clock = [instant]
    monkeypatch.setattr(orders, "now", lambda: clock[0])
    client.headers.update(auth(client))
    client.address = client.post("/api/addresses", json={
        "address": "123 Main Road", "city": "Bangalore"
    }).json()["id"]
    client.clock = clock
    return client


def auth(client):
    token = client.post("/api/eval/token", json={"city": "Bangalore", "diet": "nonveg"}).json()["token"]
    return {"Authorization": "Bearer " + token}


def add(c, dish="D0001", qty=1):
    return c.post(ITEM, json={"dish_id": dish, "quantity": qty})


def preview(c, **extra):
    return c.post(PREVIEW, json={"address_id": c.address, **extra})


def key(response):
    assert response.status_code == 200, response.text
    return {"confirmation_id": response.json()["confirmation_id"]}


def test_seed_twice(shop, data, engine):
    with Session(engine) as db, db.begin():
        assert seed(db, data) == (120, 3000)
        assert db.scalar(select(func.count()).select_from(Restaurant)) == 120
        assert db.scalar(select(func.count()).select_from(Dish)) == 3000
        assert db.scalar(select(func.count()).select_from(Dish).where(Dish.spice_level == 0)) == 430
        assert db.get(Restaurant, "R007").description == data[0][6]["description"]
    rows = shop.get("/api/restaurants").json()
    assert len(rows) == 20 and any(r["id"] == "R007" for r in rows)
    assert sum(r["is_open"] for r in rows) > 1


def test_filters(shop, data):
    r = data[0][0]
    params = {"city": "Bengaluru", "name": r["name"], "cuisine": r["cuisine"],
              "min_rating": r["rating"], "is_open": True}
    rows = shop.get("/api/restaurants", params=params).json()
    assert rows and all(x["name"].startswith(r["name"]) for x in rows)
    assert shop.get("/api/restaurants", params={"max_eta": 1}).json() == []
    menu = "/api/restaurants/R001/menu"
    params = {"diet": "veg", "allergens": ["gluten", "soy"], "min_price": 343, "max_price": 343}
    items = shop.get(menu, params=params).json()
    assert items and all(x["price"] == 343 and x["veg_type"] == "veg"
                         and not set(x["allergens"]) & {"gluten", "soy"} for x in items)
    shop.patch("/api/addresses/" + shop.address, json={"latitude": r["lat"], "longitude": r["lng"]})
    items = shop.get(menu, params={"address_id": shop.address}).json()
    assert len(items) == 25 and all(x["eta_minutes"] == x["prep_minutes"] for x in items)
    assert shop.get(menu, params={"spice_level": 6}).status_code == 422


@pytest.mark.parametrize("diet", ["veg", "jain", "eggetarian"])
def test_diet(shop, diet):
    shop.patch("/api/profile", json={"diet": diet, "allergens": ["gluten"]})
    items = shop.get("/api/restaurants/R001/menu?diet=nonveg").json()
    assert items
    for item in items:
        assert item["veg_type"] == "veg" or (diet == "eggetarian" and item["veg_type"] == "egg")
        assert diet != "jain" or item["jain_friendly"]
        assert "gluten" not in item["allergens"]
    assert add(shop, "D0002").status_code == 409
    assert add(shop, "D0003").status_code == 409


def test_cart(shop, data):
    assert add(shop, next(d["id"] for d in data[1] if d["restaurant_id"] == "R013")).status_code == 409
    for bad in (0, -1, True, 51):
        assert add(shop, qty=bad).status_code == 422
    assert add(shop, qty=2).json()["total"] == 686
    assert add(shop).json()["total"] == 1029
    assert add(shop, qty=48).status_code == 422
    assert add(shop, "D0026").status_code == 409
    assert shop.get(CART, headers=auth(shop)).json()["items"] == []
    assert shop.patch(ITEM + "/D0001", json={"quantity": 1}).json()["total"] == 343
    assert add(shop, "D0002").json()["total"] == 629
    assert shop.delete(ITEM + "/D0001").json()["total"] == 286
    assert shop.delete(CART).json()["items"] == []
    assert preview(shop).status_code == 409


def test_confirmation(shop, engine):
    add(shop)
    other = auth(shop)
    assert shop.post(PREVIEW, headers=other, json={"address_id": shop.address}).status_code == 404
    token = key(preview(shop))
    assert shop.post(PLACE, json={}).status_code == 422
    assert shop.post(PLACE, json={"confirmation_id": str(uuid4())}).status_code == 409
    assert shop.post(PLACE, headers=other, json=token).status_code == 409
    shop.clock[0] += timedelta(minutes=5)
    assert shop.post(PLACE, json=token).status_code == 409
    token = key(preview(shop))
    add(shop)
    shop.patch(ITEM + "/D0001", json={"quantity": 1})
    assert shop.post(PLACE, json=token).status_code == 409
    token = key(preview(shop))
    shop.patch("/api/addresses/" + shop.address, json={"address": "456 New Street"})
    assert shop.post(PLACE, json=token).status_code == 409
    token = key(preview(shop))
    shop.patch("/api/profile", json={"budget": 600})
    assert shop.post(PLACE, json=token).status_code == 409
    token = key(preview(shop))
    with Session(engine) as db, db.begin():
        db.get(Dish, "D0001").price += 1
    assert shop.post(PLACE, json=token).json()["detail"]["code"] == "changed_order"
    token = key(preview(shop))
    with Session(engine) as db, db.begin():
        db.get(Restaurant, "R001").is_open = False
    assert shop.post(PLACE, json=token).json()["detail"]["code"] == "closed"


def test_budget_and_high_value(shop):
    shop.patch("/api/profile", json={"budget": 500})
    add(shop, qty=6)
    assert preview(shop, max_total=2000).status_code == 409
    response = preview(shop, max_total=2100)
    token = key(response)
    assert response.json()["warnings"] and response.json()["requires_high_confirmation"]
    assert shop.post(PLACE, json={**token, "override_budget": True}).status_code == 409
    assert shop.post(PLACE, json={**token, "high_verified": True}).status_code == 422
    new = key(shop.post(HIGH, json=token))
    assert new != token
    assert shop.post(HIGH, json=token).status_code == 409
    assert shop.post(PLACE, json=new).json()["detail"]["code"] == "budget_override"
    assert shop.post(PLACE, json={**new, "override_budget": True}).status_code == 201


def test_order_isolation_replay_and_lifecycle(shop, engine):
    add(shop)
    token = key(preview(shop))
    result = shop.post(PLACE, json=token)
    assert result.status_code == 201 and result.json()["status"] == "PLACED"
    assert shop.get(CART).json()["items"] == []
    add(shop)
    assert shop.post(PLACE, json=token).status_code == 409
    path = ORDERS + "/" + result.json()["id"]
    other = auth(shop)
    assert shop.get(ORDERS, headers=other).json() == []
    assert shop.get(path, headers=other).status_code == 404
    assert shop.post(path + "/cancel", headers=other).status_code == 404
    with Session(engine) as db, db.begin():
        db.get(Dish, "D0001").price = 999
    start = shop.clock[0]
    eta = result.json()["eta_minutes"]
    for minute, status in [(1, "ACCEPTED"), (3, "PREPARING"), (eta - 5, "OUT_FOR_DELIVERY"), (eta, "DELIVERED")]:
        shop.clock[0] = start + timedelta(minutes=minute)
        tracked = shop.get(path).json()
        assert tracked["status"] == status and tracked["items"][0]["price"] == 343
        if minute >= 3:
            assert shop.post(path + "/cancel").status_code == 409
    assert len(shop.get(ORDERS).json()[0]["history"]) == 5
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Order)) == 1
        assert db.scalar(select(func.count()).select_from(StatusEvent)) == 5


def test_cancel(shop):
    add(shop)
    path = ORDERS + "/" + shop.post(PLACE, json=key(preview(shop))).json()["id"]
    shop.clock[0] += timedelta(minutes=2)
    assert shop.post(path + "/cancel").json()["status"] == "CANCELLED"
    shop.clock[0] += timedelta(days=1)
    assert shop.get(path).json()["status"] == "CANCELLED"
    assert shop.post(path + "/cancel").status_code == 409


def test_threshold_and_allergen_recheck(shop, engine):
    with Session(engine) as db, db.begin():
        db.get(Dish, "D0001").price = 400
    shop.patch("/api/profile", json={"allergens": ["peanut"]})
    add(shop, qty=5)
    response = preview(shop, max_total=2000)
    assert response.json()["total"] == 2000
    assert not response.json()["requires_high_confirmation"]
    token = key(response)
    with Session(engine) as db, db.begin():
        db.get(Dish, "D0001").allergens = ["peanut"]
    assert shop.post(PLACE, json=token).json()["detail"]["code"] == "unsafe_dish"
    assert shop.get(CART).json()["total"] == 2000
    assert shop.get(ORDERS).json() == []


def test_high_value_rotation_keeps_expiry(shop):
    add(shop, qty=6)
    first = preview(shop)
    shop.clock[0] += timedelta(minutes=4)
    second = shop.post(HIGH, json=key(first))
    assert first.json()["expires_at"] == second.json()["expires_at"]
    shop.clock[0] += timedelta(minutes=1)
    assert shop.post(PLACE, json=key(second)).json()["detail"]["code"] == "expired_confirmation"


def test_invalid_dataset_link(data, tmp_path):
    import json

    restaurants, dishes = data
    broken = [{**dishes[0], "restaurant_id": "R999"}, *dishes[1:]]
    (tmp_path / "restaurants.json").write_text(json.dumps(restaurants))
    (tmp_path / "dishes.json").write_text(json.dumps(broken))
    with pytest.raises(ValueError, match="linked dishes"):
        load_data(tmp_path)
