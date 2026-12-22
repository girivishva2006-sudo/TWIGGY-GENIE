import json
import secrets
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import pytest
from jsonschema import Draft202012Validator
from sqlalchemy.orm import Session

from backend.app.services import orders
from scripts.seed import load_data, seed
from .test_accounts import bearer
from .test_mcp import LIST, post

NAMES = set("""
search_restaurants get_menu add_to_cart view_cart preview_order place_order track_order
cancel_order update_cart_item remove_cart_item clear_cart list_addresses add_address
confirm_high_value_order
""".split())
PROFILE = {"city": "Bangalore", "diet": "veg", "allergens": ["gluten"]}
ITEM = {"dish_id": "D0001", "quantity": 1}
HOME = {"address": "12 Lake Road", "city": "Bengaluru"}


@pytest.fixture(scope="module")
def catalog_data():
    return load_data(Path("data"))


@pytest.fixture
def rpc(client, engine, catalog_data):
    with Session(engine) as db, db.begin():
        seed(db, catalog_data)
    default = bearer(client.post("/api/eval/token", json=PROFILE))
    tools = post(client, default, LIST).json()["result"]["tools"]
    schemas = {t["name"]: Draft202012Validator(t["outputSchema"]) for t in tools}

    def call(tool_name, auth=None, error=None, **args):
        response = post(client, auth or default, {
            "jsonrpc": "2.0", "id": 3, "method": "tools/call",
            "params": {"name": tool_name, "arguments": args},
        })
        assert response.status_code == 200
        result = response.json()["result"]
        payload = result["structuredContent"]
        assert json.loads(result["content"][0]["text"]) == payload
        assert result["isError"] == (error is not None), payload.get("error", {}).get("code")
        if error:
            assert payload["error"]["code"] == error
        if tool_name in schemas:
            schemas[tool_name].validate(payload)
        return payload

    call.tools = tools
    call.auth = default
    return call


def test_discovery_and_filters(rpc, catalog_data):
    assert {t["name"] for t in rpc.tools} == NAMES
    for tool in rpc.tools:
        for key in ("inputSchema", "outputSchema"):
            Draft202012Validator.check_schema(tool[key])
        assert not tool["inputSchema"]["additionalProperties"]
        assert "user_id" not in tool["inputSchema"]["properties"]
        assert tool["annotations"]["readOnlyHint"] == (tool["name"] in {
            "search_restaurants", "get_menu", "view_cart", "list_addresses"})
    rows = rpc("search_restaurants", city="Bangalore", is_open=True)["restaurants"]
    assert any(r["id"] == "R007" for r in rows)
    assert all("description" not in r and r["is_open"] for r in rows)
    assert catalog_data[0][6]["description"] not in json.dumps(rows)
    assert not rpc("search_restaurants", max_eta=1)["restaurants"]
    first = catalog_data[0][0]
    matches = rpc("search_restaurants", cuisine=first["cuisine"], min_rating=first["rating"],
                  name=first["name"])["restaurants"]
    assert any(r["id"] == "R001" for r in matches)
    menu = rpc("get_menu", restaurant_id="R001", diet="nonveg", allergens=["soy"],
               min_price=343, max_price=343, spice_level=catalog_data[1][0]["spice_level"])["dishes"]
    assert menu and all(d["price"] == 343 and d["veg_type"] == "veg"
                        and not {"gluten", "soy"}.intersection(d["allergens"]) for d in menu)


def test_cart_and_validation(rpc):
    for args in ({"quantity": 0}, {"quantity": True}, {"quantity": "1"}, {"quantity": 51},
                 {"dish_id": "Pizza"}, {"user_id": str(uuid4())}):
        rpc("add_to_cart", error="invalid_arguments", **{**ITEM, **args})
    rpc("get_menu", restaurant_id="R001", is_open="false", error="invalid_arguments")
    rpc("preview_order", max_total=-1, error="invalid_arguments")
    rpc("unknown", error="unknown_tool")
    for dish in ("D0002", "D0003"):
        rpc("add_to_cart", dish_id=dish, quantity=1, error="unsafe_dish")
    rpc("add_to_cart", dish_id="D0301", quantity=1, error="closed")
    rpc("add_to_cart", **ITEM)
    cart = rpc("add_to_cart", **ITEM)
    assert len(cart["items"]) == 1 and cart["total"] == 686
    assert rpc("update_cart_item", dish_id="D0001", quantity=3)["total"] == 1029
    assert rpc("view_cart")["items"][0]["quantity"] == 3
    assert rpc("remove_cart_item", dish_id="D0001")["items"] == []
    rpc("add_to_cart", **ITEM)
    assert rpc("clear_cart")["total"] == 0
    rpc("preview_order", error="empty_cart")
    assert rpc("list_addresses")["addresses"] == []


def test_eval_order_and_isolation(rpc, client):
    other = bearer(client.post("/api/eval/token", json=PROFILE))
    rpc("add_to_cart", **ITEM)
    assert rpc("view_cart", auth=other)["items"] == []
    quote = rpc("preview_order", max_total=350)
    assert quote["total"] == 343 and quote["eta_minutes"] > 0
    assert "description" not in quote["restaurant"]
    assert "Synthetic evaluation" in quote["delivery"]["address"]
    assert quote["delivery"]["latitude"] == 12.9716
    assert not rpc("list_addresses", auth=other)["addresses"]
    rpc("preview_order", address_id=quote["delivery"]["id"], auth=other, error="address_missing")
    token = {"confirmation_id": quote["confirmation_id"]}
    rpc("place_order", error="invalid_arguments")
    rpc("place_order", auth=other, error="invalid_confirmation", **token)
    order = rpc("place_order", **token)
    assert order["status"] == "PLACED" and order["delivery"] == quote["delivery"]
    rpc("place_order", error="invalid_confirmation", **token)
    assert rpc("view_cart")["items"] == []
    for action in ("track_order", "cancel_order"):
        rpc(action, auth=other, order_id=order["id"], error="order_missing")
    assert rpc("track_order", order_id=order["id"])["status"] == "PLACED"
    assert rpc("cancel_order", order_id=order["id"])["status"] == "CANCELLED"


def test_regular_address_selection(rpc, client):
    creds = {"email": "customer@example.com", "password": secrets.token_urlsafe()}
    client.post("/api/auth/signup", json=dict(PROFILE, name="Regular", **creds))
    auth = bearer(client.post("/api/auth/login", json=creds))
    rpc("add_to_cart", auth=auth, **ITEM)
    rpc("preview_order", auth=auth, error="address_required")
    home = rpc("add_address", auth=auth, **HOME)
    first = rpc("preview_order", auth=auth)
    assert first["delivery"]["id"] == home["id"]
    rpc("add_address", auth=auth, address="55 Oak Road", city="Bangalore")
    rpc("place_order", auth=auth, confirmation_id=first["confirmation_id"], error="invalid_confirmation")
    rpc("preview_order", auth=auth, error="address_ambiguous")
    assert len(rpc("list_addresses", auth=auth)["addresses"]) == 2
    quote = rpc("preview_order", auth=auth, address_id=home["id"])
    assert rpc("place_order", auth=auth, confirmation_id=quote["confirmation_id"])["total"] == 343


def test_expiry_and_invalidation(rpc, client, monkeypatch):
    start = datetime(2026, 1, 1, tzinfo=UTC)
    monkeypatch.setattr(orders, "now", lambda: start)
    rpc("add_to_cart", **ITEM)
    original = rpc("preview_order")["confirmation_id"]
    monkeypatch.setattr(orders, "now", lambda: start + timedelta(minutes=5))
    rpc("place_order", confirmation_id=original, error="expired_confirmation")
    for change in (
        lambda: rpc("update_cart_item", dish_id="D0001", quantity=2),
        lambda: client.patch("/api/profile", headers=rpc.auth, json={"budget": 800}),
        lambda: client.patch("/api/addresses/" + rpc("list_addresses")["addresses"][0]["id"],
                             headers=rpc.auth, json={"address": "123 Main Street"}),
    ):
        token = rpc("preview_order")["confirmation_id"]
        change()
        rpc("place_order", confirmation_id=token, error="invalid_confirmation")


def test_high_value_budget(rpc, client):
    client.patch("/api/profile", headers=rpc.auth, json={"budget": 500})
    rpc("add_to_cart", dish_id="D0001", quantity=6)
    rpc("preview_order", max_total=2000, error="maximum_exceeded")
    quote = rpc("preview_order", max_total=2100)
    assert quote["warnings"] and quote["requires_high_confirmation"]
    old = quote["confirmation_id"]
    rpc("place_order", confirmation_id=old, override_budget=True, error="high_value")
    updated = rpc("confirm_high_value_order", confirmation_id=old)
    assert updated["expires_at"] == quote["expires_at"] and "description" not in updated["restaurant"]
    rpc("place_order", confirmation_id=old, error="invalid_confirmation")
    token = updated["confirmation_id"]
    rpc("place_order", confirmation_id=token, error="budget_override")
    assert rpc("place_order", confirmation_id=token, override_budget=True)["total"] == 2058


def test_safe_errors(rpc, monkeypatch):
    from backend.app.services import cart

    def broken(*args):
        raise RuntimeError("private diagnostic marker")

    monkeypatch.setattr(cart, "view_cart", broken)
    payload = rpc("view_cart", error="internal_error")
    assert "private diagnostic marker" not in json.dumps(payload)
