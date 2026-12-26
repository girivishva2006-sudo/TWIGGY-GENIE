"""Provider proposals are untrusted, including on the first turn."""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent.provider import Call, Reply
from backend.app.models.commerce import Dish, Restaurant
from .test_agent import ITEM, agent, catalog
from .test_conversations import DONE, MENU, chat
from .test_stream import send

FIND = "Find spicy chicken dishes under Rs 400 in Chennai without shellfish."
ONE = "Find one restaurant in Chennai serving chicken dishes."
ADD = "Add the cheapest suitable chicken dish to my cart."
SEARCH = Call("search_restaurants", {})
WRITE = Call("add_to_cart", ITEM)


@pytest.fixture
def chennai(chat, client, engine):
    client.patch("/api/profile", headers=chat.auth, json={
        "city": "Chennai", "diet": "nonveg", "budget": 800, "allergens": ["shellfish"],
    }).raise_for_status()
    with Session(engine) as db, db.begin():
        r = db.get(Restaurant, "R001")
        r.city, r.is_open, r.lat, r.lng = "Chennai", True, 13.08, 80.27
        for d in db.scalars(select(Dish).where(Dish.restaurant_id == r.id)):
            d.name, d.veg_type, d.price = "Chicken curry", "nonveg", 500
            d.spice_level, d.allergens, d.prep_minutes = 4, [], 10
        for i, price in enumerate([300, 200, 100, 90, 80, 400], 1):
            db.get(Dish, f"D{i:04}").price = price
        db.get(Dish, "D0003").allergens = ["shellfish"]
        db.get(Dish, "D0004").name = "Pepper fish"
        db.get(Dish, "D0005").spice_level = 1


@pytest.mark.parametrize("resume", [False, True])
def test_discovery_restricts_declarations_and_execution(chat, client, monkeypatch, resume):
    cid = chat("Hello")["conversation_id"] if resume else None
    offered = []
    generate = chat.script.generate

    async def observe(message, history, tools):
        offered.append({t["name"] for t in tools})
        return await generate(message, history, tools)

    monkeypatch.setattr(chat.script, "generate", observe)
    result = chat("Find restaurants", WRITE, DONE, cid=cid)
    assert not client.get("/api/cart", headers=chat.auth).json()["items"]
    assert result["error"] == "clarification_required" and not result["traces"]
    assert offered == [{"search_restaurants", "get_menu"}]


@pytest.mark.parametrize("text,call", [
    ("Show my cart", WRITE), ("Add D0001", Call("add_to_cart", {**ITEM, "quantity": 2})),
    ("Add D0001 or D0003", WRITE), ("Find restaurants", Call("list_addresses", {})),
    ("Help", Call("preview_order", {})),
])
def test_no_implicit_authority(chat, text, call):
    result = chat(text, call, DONE)
    assert result["error"] == "clarification_required" and not result["traces"]


def test_limit_and_cheapest_among_shown(chennai, chat, client):
    empty = Call("get_menu", {"restaurant_id": "R001", "max_price": 1})
    result = chat(FIND, SEARCH, SEARCH, MENU, MENU, empty)
    assert result["error"] == "iteration_limit" and result["provider_requests"] == 5
    assert "incomplete" in result["response"].lower() and "D0002" in result["response"]
    assert {d["id"] for d in result["results"][2]["data"]["dishes"]} == {"D0001", "D0002"}
    added = chat(ADD, cid=result["conversation_id"])
    assert not added["provider_requests"] and not added["error"]
    assert "shown" in added["response"]
    items = client.get("/api/cart", headers=chat.auth).json()["items"]
    assert [(i["dish_id"], i["quantity"]) for i in items] == [("D0002", 1)]


def test_rest_and_stream_partial_after_rejection(chennai, chat, send):
    steps = (SEARCH, SEARCH, MENU, Call("clear_cart", {}))
    rest = chat(ONE, *steps)
    end = send(ONE, *steps)[-1]
    assert end["type"] == "error" and end["code"] == rest["error"] == "clarification_required"
    assert rest["response"] == end["result"]["response"]
    assert "R001" in rest["response"] and "incomplete" in rest["response"].lower()
    assert len(rest["traces"]) == 3 and rest["provider_requests"] == 4


def test_explicit_compound_and_change(chat, client):
    added = chat("Add 2 of D0001 to my cart and preview",
                 Call("add_to_cart", {**ITEM, "quantity": 2}), Call("preview_order", {}), DONE)
    assert not added["error"] and added["approval"] is None
    assert [t["tool"] for t in added["traces"]] == ["add_to_cart", "preview_order"]
    assert "confirmation_id" not in str(added)
    changed = chat("Change the quantity of D0001 to 3", cid=added["conversation_id"])
    assert not changed["provider_requests"] and not changed["error"]
    assert client.get("/api/cart", headers=chat.auth).json()["items"][0]["quantity"] == 3
    assert not client.get("/api/orders", headers=chat.auth).json()


def test_discovery_blocked_batch_and_partial_menu(chennai, chat, client):
    attempt = Reply(calls=(SEARCH, WRITE))
    result = chat(FIND, MENU, attempt)
    assert result["error"] == "clarification_required"
    assert [t["tool"] for t in result["traces"]] == ["get_menu"]
    assert "incomplete" in result["response"].lower() and "D0002" in result["response"]
    assert not client.get("/api/cart", headers=chat.auth).json()["items"]


def test_profile_and_conversation_filters_apply_to_search_and_menu(chennai, chat, client):
    client.patch("/api/profile", headers=chat.auth, json={"budget": 250, "allergens": []}).raise_for_status()
    result = chat(FIND, SEARCH, MENU, DONE)
    assert [d["id"] for d in result["results"][1]["data"]["dishes"]] == ["D0002"]
    assert "R001" in {r["id"] for r in result["results"][0]["data"]["restaurants"]}
    for request in ("Find spicy chicken within 1 minute", "Find chicken, veg only"):
        result = chat(request, SEARCH, MENU, DONE)
        assert "R001" not in {r["id"] for r in result["results"][0]["data"]["restaurants"]}
        assert not result["results"][1]["data"]["dishes"]
    wrong = chat(FIND, Call("get_menu", {"city": "Delhi", "restaurant_id": "R001"}))
    assert wrong["error"] == "city_mismatch" and not wrong["results"]


def test_no_matches(chennai, chat):
    result = chat(FIND, Call("get_menu", {"restaurant_id": "R001", "max_eta": 1}),
                  Reply(text="Invented chicken D9999"))
    assert "No matching dishes" in result["response"] and "D9999" not in str(result)
    assert not chat(ADD, cid=result["conversation_id"])["traces"]


def test_negation_is_not_a_positive_match(chennai, chat):
    result = chat("Find chicken dishes that are not spicy", MENU, DONE)
    assert [d["id"] for d in result["results"][0]["data"]["dishes"]] == ["D0005"]
    excluded = chat("Find anything but chicken", MENU, DONE)
    assert "can't verify" in excluded["response"] and not excluded["traces"]


def test_scope_is_all_shown_menus_not_last_menu(chennai, chat, engine):
    with Session(engine) as db, db.begin():
        other = db.get(Restaurant, "R002")
        other.city, other.is_open = "Chennai", True
        for d in other.dishes:
            d.price = 500
        dish = other.dishes[0]
        dish.name, dish.veg_type, dish.spice_level = "Chicken roast", "nonveg", 5
        dish.price, dish.allergens = 250, []
        other_id = dish.id
    result = chat(FIND, MENU, Call("get_menu", {"restaurant_id": "R002"}), DONE)
    assert all(i in result["response"] for i in ("D0002", other_id))
    picked = chat(ADD, cid=result["conversation_id"])
    assert picked["results"][0]["data"]["items"][0]["dish_id"] == "D0002"


@pytest.mark.parametrize("change", ["tie", "price", "allergen", "intervening"])
def test_cheapest_requires_current_unambiguous_references(chennai, chat, engine, client, change):
    if change == "tie":
        with Session(engine) as db, db.begin():
            db.get(Dish, "D0001").price = 200
    cid = chat(FIND, MENU, DONE)["conversation_id"]
    if change == "intervening":
        chat("Hello", cid=cid)
    with Session(engine) as db, db.begin():
        if change == "price":
            db.get(Dish, "D0002").price = 350
        if change == "allergen":
            db.get(Dish, "D0002").allergens = ["shellfish"]
    result = chat(ADD, cid=cid)
    assert not result["provider_requests"]
    if change == "tie":
        assert "share the lowest price" in result["response"]
    assert not client.get("/api/cart", headers=chat.auth).json()["items"]
