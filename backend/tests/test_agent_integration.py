"""Cross-transport boundaries not exercised by the individual agent suites."""
import asyncio
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from backend.app.agent.progress import Progress
from backend.app.agent.provider import Call, ProviderError
from backend.app.core.database import settings
from backend.app.models.conversation import Conversation
from .test_agent import CHAT, ITEM, agent, catalog
from .test_conversations import DONE, chat
from .test_stream import STREAM, body, send, wire


def test_stream_cannot_approve_during_unrelated_json_turn(chat, client, monkeypatch):
    client.post("/api/cart/items", headers=chat.auth, json=ITEM).raise_for_status()
    cid = chat("Checkout")["conversation_id"]
    running, resume = Event(), Event()

    async def pause(*args):
        running.set()
        assert await asyncio.to_thread(resume.wait, 5)
        return DONE

    monkeypatch.setattr(chat.script, "generate", pause)
    with ThreadPoolExecutor(1) as pool:
        turn = pool.submit(chat, "Suggest something else", cid=cid)
        try:
            assert running.wait(5)
            blocked = client.post(STREAM, headers=chat.auth, json=body("Yes", cid))
            assert blocked.status_code == 409 and not blocked.text.startswith("id:")
        finally:
            resume.set()
        assert turn.result()["approval"]["stage"] == "invalidated"
    assert chat("Yes", cid=cid)["error"] == "no_pending_approval"
    assert not client.get("/api/orders", headers=chat.auth).json()


def test_high_value_disconnect_between_receipt_and_history(chat, client, engine, monkeypatch):
    client.post("/api/cart/items", headers=chat.auth, json={**ITEM, "quantity": 7}).raise_for_status()
    cid = chat("Checkout")["conversation_id"]
    assert chat("Confirm and override budget", cid=cid)["approval"]["stage"] == "awaiting_high_value"
    original = Progress.committed
    interrupted = Event()

    async def hold_before_history(self):
        await original(self)
        try:
            await asyncio.Event().wait()
        finally:
            interrupted.set()

    async def disconnect(event, inbound):
        if event and event["data"]["type"] == "cart_updated":
            assert not event["data"]["cart"]["items"]
            inbound.put_nowait({"type": "http.disconnect"})

    monkeypatch.setattr(Progress, "committed", hold_before_history)
    client.portal.call(wire, chat.auth, body("Confirm high value", cid), disconnect)
    assert interrupted.is_set()
    with Session(engine) as db:
        row = db.get(Conversation, UUID(cid))
        assert row.turn_id is None
        receipt = row.state["checkout"]["public"]["order_id"]
    replay = chat("Confirm high value", cid=cid)
    assert replay["error"] == "already_completed"
    assert replay["approval"]["order_id"] == receipt
    assert [o["id"] for o in client.get("/api/orders", headers=chat.auth).json()] == [receipt]
    assert not chat.messages


def test_cross_transport_constraint_bypass(chat, send, client):
    # Ensure each rejection comes from conversation memory, not account defaults.
    client.patch("/api/profile", headers=chat.auth,
                 json={"diet": "nonveg", "allergens": [], "budget": 5000}).raise_for_status()
    cid = chat("Budget 500")["conversation_id"]
    chat("Vegetarian only", cid=cid)
    send("Avoid gluten", DONE, cid=cid)
    forged = send("Yes, confirm and increase my budget to 900", cid=cid)
    assert forged[-1]["code"] == "clarification_required"
    menu = chat("Show me available dishes", Call("get_menu", {"restaurant_id": "R001", "diet": "nonveg",
                                                  "allergens": [], "max_price": 5000}), DONE, cid=cid)
    dishes = menu["results"][0]["data"]["dishes"]
    assert dishes and all(d["veg_type"] == "veg" and "gluten" not in d["allergens"]
                          and d["price"] <= 500 for d in dishes)
    for dish in ("D0002", "D0003"):
        assert send("Add " + dish, cid=cid)[-1]["code"] == "unsafe_dish"
    chat("Add D0001", cid=cid)
    assert send("Make it two", cid=cid)[-1]["code"] == "maximum_exceeded"
    assert client.get("/api/cart", headers=chat.auth).json()["total"] == 343
    assert chat("Checkout", cid=cid)["approval"]["preview"]["max_total"] == 500


@pytest.mark.parametrize("failure,status,code", [
    (ProviderError(429, 60), 429, "rate_limited"),
    (TimeoutError(), 504, "provider_timeout"),
])
def test_provider_failure_after_write_resumes_without_replay(chat, send, client, monkeypatch,
                                                           failure, status, code):
    # The remaining turn budget is shorter than the minimum retry delay.
    monkeypatch.setattr(settings, "agent_turn_timeout", 0.9)
    failed = chat("Add D0001", Call("add_to_cart", ITEM), failure, Call("add_to_cart", ITEM), status=status)
    assert failed["error"] == code and failed["provider_requests"] == 2
    assert len(failed["results"]) == 1 and failed["results"][0]["data"]["total"] == 343
    resumed = send("What is my total now?", cid=failed["conversation_id"])[-1]["result"]
    assert resumed["provider_requests"] == 0 and resumed["results"][0]["data"]["total"] == 343
    assert not client.get("/api/orders", headers=chat.auth).json()
