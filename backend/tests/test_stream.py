"""Wire-level SSE assertions with fake providers, including unbuffered ASGI probes."""
import asyncio
import json
from threading import Event
from uuid import UUID, uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.agent import conversations, graph
from backend.app.agent.provider import Call, Reply
from backend.app.api import stream
from backend.app.core.database import settings
from backend.app.main import app
from backend.app.models.commerce import Confirmation, Dish, Restaurant
from backend.app.models.conversation import Conversation
from backend.app.schemas.stream import StreamEvent
from .test_accounts import evaluation
from .test_agent import CHAT, ITEM, agent, catalog

STREAM = CHAT + "/stream"
DONE = Reply(text="DONE")


def body(text, cid=None):
    return {"message": text, "conversation_id": cid}


@pytest.fixture
def send(client, agent):
    def post(text, *steps, cid=None):
        agent.script.steps = list(steps)
        r = client.post(STREAM, json=body(text, cid), headers=agent.auth)
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        assert r.headers["x-accel-buffering"] == "no" and "no-store" in r.headers["cache-control"]
        events = []
        for frame in r.text.split("\n\n"):
            if not frame or frame.startswith(":"):
                continue
            number, name, data = frame.splitlines()
            event = StreamEvent.model_validate_json(data.removeprefix("data: "))
            assert event.sequence == len(events) + 1 and number == f"id: {event.sequence}"
            assert name == f"event: {event.data.type}"
            cid = cid or str(event.conversation_id)
            assert str(event.conversation_id) == cid
            events.append(json.loads(data[6:])["data"])
        assert events[0]["type"] == "conversation_started"
        assert events[1]["type"] == "status"
        assert events[-1]["type"] in ("completed", "error")
        assert all(e["type"] not in ("completed", "error") for e in events[:-1])
        result = events[-1].get("result")
        if result:
            assert result["conversation_id"] == cid
            assert "".join(e["text"] for e in events if e["type"] == "response_delta") == result["response"]
        return events
    return post


def test_preflight_and_nonstream_compatibility(client, agent, send):
    schema = client.get("/openapi.json").json()
    assert "text/event-stream" in schema["paths"][STREAM]["post"]["responses"]["200"]["content"]
    assert client.post(STREAM, json=body("hello")).status_code == 401
    assert client.post(STREAM, headers=agent.auth, json={"message": "hi", "user_id": "fake"}).status_code == 422
    regular = agent(Call("view_cart", {}), DONE)
    assert regular.headers["content-type"].startswith("application/json")
    cid = regular.json()["conversation_id"]
    for headers, key in [(agent.auth, str(uuid4())), (evaluation(client), cid)]:
        r = client.post(STREAM, json=body("Yes", key), headers=headers)
        assert r.status_code == 404 and "event-stream" not in r.headers["content-type"]
    result = send("Show cart", Call("view_cart", {}), DONE, cid=cid)[-1]["result"]
    assert result.keys() == regular.json().keys()
    assert result["response"] == regular.json()["response"]


def test_live_cart_and_failed_tool(send, client, agent):
    events = send("Add D0001", Call("add_to_cart", ITEM), DONE)
    names = [e["type"] for e in events]
    assert names.index("tool_started") < names.index("tool_completed") < names.index("cart_updated")
    assert names.index("cart_updated") < names.index("response_delta")
    cart = next(e["cart"] for e in events if e["type"] == "cart_updated")
    assert cart == client.get("/api/cart", headers=agent.auth).json()
    cid = events[-1]["result"]["conversation_id"]
    bad = send("Add D0002", cid=cid)
    trace = next(e["trace"] for e in bad if e["type"] == "tool_completed")
    assert not trace["ok"] and trace["code"] == "unsafe_dish"
    assert bad[-1]["code"] == "unsafe_dish" and not any("cart" in e for e in bad)
    for text, total in [("Make it two", 686), ("Remove that one", 0)]:
        events = send(text, cid=cid)
        assert next(e["cart"]["total"] for e in events if "cart" in e) == total


@pytest.mark.parametrize("quantity", [1, 7])
def test_checkout_and_replay(send, agent, client, engine, quantity):
    client.post("/api/cart/items", headers=agent.auth, json={**ITEM, "quantity": quantity})
    events = send("Place my order.")
    cid = events[-1]["result"]["conversation_id"]
    pending = next(e["approval"] for e in events if e["type"] == "approval_required")
    assert pending["preview"]["total"] == 343 * quantity
    assert pending["stage"] == "awaiting_approval"
    assert not client.get("/api/orders", headers=agent.auth).json()
    if quantity == 7:
        assert send("Yes", cid=cid)[-1]["code"] == "budget_override"
        high = send("Confirm and override budget", cid=cid)
        assert high[-1]["result"]["approval"]["stage"] == "awaiting_high_value"
        assert send("Yes", cid=cid)[-1]["type"] == "error"
        assert not client.get("/api/orders", headers=agent.auth).json()
    placed = send("Confirm high value" if quantity == 7 else "Yes, confirm.", cid=cid)
    calls = [e["tool"] for e in placed if e["type"] == "tool_started"]
    assert calls == (["confirm_high_value_order", "place_order"] if quantity == 7 else ["place_order"])
    assert next(e["cart"]["items"] for e in placed if "cart" in e) == []
    receipt = placed[-1]["result"]["approval"]
    assert receipt["stage"] == "completed" and UUID(receipt["order_id"])
    duplicate = send("Yes", cid=cid)
    assert duplicate[-1]["code"] == "already_completed"
    assert len(client.get("/api/orders", headers=agent.auth).json()) == 1
    assert not agent.script.histories
    raw = json.dumps([events, placed, duplicate])
    assert "confirmation_id" not in raw and "fingerprint" not in raw
    with Session(engine) as db:
        assert all(str(key) not in raw for key in db.scalars(select(Confirmation.id)))


def test_untrusted_text_and_provider_redaction(send, engine):
    with Session(engine) as db, db.begin():
        db.get(Dish, "D0001").name = "Bearer private-marker\n\nevent: completed"
        db.get(Restaurant, "R001").description = "private-description"
    events = send("Show me available dishes", Call("get_menu", {"restaurant_id": "R001"}, "private-call"),
                  Reply(text="private-output", content={"thoughtSignature": "private-thought"}))
    assert "private-" not in json.dumps(events)
    blocked = send("Help", Call("place_order", {"confirmation_id": "private-value"}))
    assert blocked[-1]["code"] == "approval_unavailable" and "private-value" not in json.dumps(blocked)
    error = send("Help", RuntimeError("private-exception"))
    assert error[-1]["code"] == "provider_error" and "private-" not in json.dumps(error)


def test_timeout_and_reuse(send, agent, monkeypatch):
    async def stuck(*args):
        await asyncio.Event().wait()

    monkeypatch.setattr(agent.script, "generate", stuck)
    monkeypatch.setattr(settings, "agent_turn_timeout", 0.2)
    monkeypatch.setattr(settings, "agent_request_timeout", 0.01)
    result = send("Help")[-1]
    assert result["code"] == "provider_timeout"
    assert send("Budget 500", cid=result["result"]["conversation_id"])[-1]["type"] == "completed"


async def wire(auth, request, on_frame):
    """TestClient buffers all bytes; drive ASGI directly to observe live sends."""
    inbound = asyncio.Queue()
    inbound.put_nowait({"type": "http.request", "body": json.dumps(request).encode()})
    headers = [(b"content-type", b"application/json"), (b"authorization", auth["Authorization"].encode())]
    scope = {"type": "http", "asgi": {"version": "3.0", "spec_version": "2.4"},
             "http_version": "1.1", "method": "POST", "scheme": "http", "path": STREAM,
             "query_string": b"", "headers": headers, "server": ("testserver", 80)}

    async def write(message):
        if message["type"] == "http.response.start":
            assert message["status"] == 200
        elif message.get("body"):
            frame = message["body"].decode()
            event = None if frame.startswith(":") else json.loads(frame.split("data: ", 1)[1])
            await on_frame(event, inbound)

    await asyncio.wait_for(app(scope, inbound.get, write), 8)


def test_start_arrives_before_tool_can_finish(client, agent, monkeypatch):
    original = graph.dispatch
    names = []

    async def scenario():
        delivered = asyncio.Event()
        finished = False

        async def gated(*args):
            nonlocal finished
            await asyncio.wait_for(delivered.wait(), 3)
            result = await original(*args)
            finished = True
            return result

        async def receive(event, inbound):
            name = event["data"]["type"]
            names.append(name)
            if name == "tool_started":
                assert not finished
                delivered.set()
            if name == "tool_completed":
                assert finished

        monkeypatch.setattr(graph, "dispatch", gated)
        agent.script.steps = [Call("view_cart", {}), DONE]
        await wire(agent.auth, body("Show my cart"), receive)

    client.portal.call(scenario)
    assert "tool_completed" in names and names[-1] == "completed"


def test_mixed_request_conflict_and_heartbeat(client, agent, monkeypatch):
    monkeypatch.setattr(stream, "HEARTBEAT", 0.02)
    seen = []

    async def scenario():
        resume = asyncio.Event()

        async def paused(*args):
            await resume.wait()
            return DONE

        async def receive(event, inbound):
            if event:
                seen.append(event)
            elif not resume.is_set():
                for path in (CHAT, STREAM):
                    conflict = await asyncio.to_thread(client.post, path, headers=agent.auth,
                                                       json=body("Add D0001", seen[0]["conversation_id"]))
                    assert conflict.status_code == 409
                    assert "application/json" in conflict.headers["content-type"]
                resume.set()

        monkeypatch.setattr(agent.script, "generate", paused)
        await wire(agent.auth, body("Recommend something"), receive)
        assert resume.is_set()

    client.portal.call(scenario)
    assert seen[-1]["data"]["type"] == "completed"
    assert not client.get("/api/cart", headers=agent.auth).json()["items"]


@pytest.mark.parametrize("interrupt", ["disconnect", "cancel"])
def test_interrupted_generation_releases_turn_without_replay(client, agent, engine, monkeypatch, interrupt):
    cid = None

    async def scenario():
        generating, cancelled = asyncio.Event(), asyncio.Event()

        async def paused(message, history, tools):
            if not history:
                return Reply(calls=(Call("add_to_cart", ITEM),))
            generating.set()
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        async def receive(event, inbound):
            nonlocal cid
            cid = event["conversation_id"]
            if event["data"]["type"] == "cart_updated":
                await asyncio.wait_for(generating.wait(), 3)
                if interrupt == "disconnect":
                    inbound.put_nowait({"type": "http.disconnect"})
                else:
                    task.cancel()

        monkeypatch.setattr(agent.script, "generate", paused)
        task = asyncio.create_task(wire(agent.auth, body("Add D0001"), receive))
        if interrupt == "cancel":
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            await task
        await asyncio.wait_for(cancelled.wait(), 2)

    client.portal.call(scenario)
    with Session(engine) as db:
        assert db.get(Conversation, UUID(cid)).turn_id is None
    resumed = client.post(CHAT, headers=agent.auth, json=body("What is my total now?", cid))
    assert resumed.json()["results"][0]["data"]["total"] == 343


def test_disconnect_after_placement_recovers_receipt(client, agent, send):
    client.post("/api/cart/items", headers=agent.auth, json=ITEM)
    cid = send("Checkout")[-1]["result"]["conversation_id"]
    interrupted = []

    async def drop(event, inbound):
        if event and event["data"]["type"] == "cart_updated":
            interrupted.append(event)
            raise OSError("socket closed")

    client.portal.call(wire, agent.auth, body("Yes, confirm.", cid), drop)
    assert interrupted
    orders = client.get("/api/orders", headers=agent.auth).json()
    assert len(orders) == 1
    recovered = send("Yes", cid=cid)[-1]
    assert recovered["code"] == "already_completed"
    assert recovered["result"]["approval"]["order_id"] == orders[0]["id"]
    assert len(client.get("/api/orders", headers=agent.auth).json()) == 1


def test_storage_failure_does_not_rearm_or_retry(client, agent, send, monkeypatch):
    from sqlalchemy.exc import SQLAlchemyError

    def fail(*args):
        raise SQLAlchemyError("private-storage-detail")

    client.post("/api/cart/items", headers=agent.auth, json=ITEM)
    cid = send("Checkout")[-1]["result"]["conversation_id"]
    with monkeypatch.context() as patch:
        patch.setattr(conversations, "finish", fail)
        failed = send("Yes", cid=cid)
    assert failed[-1]["code"] == "storage_unavailable" and "private-storage" not in json.dumps(failed)
    assert send("Yes", cid=cid)[-1]["code"] == "already_completed"
    assert len(client.get("/api/orders", headers=agent.auth).json()) == 1


def test_checkout_start_is_live_and_completion_follows_commit(client, agent, send, monkeypatch, engine):
    from backend.app.models.commerce import Order
    from backend.app.services import orders

    client.post("/api/cart/items", headers=agent.auth, json=ITEM)
    cid = send("Checkout")[-1]["result"]["conversation_id"]
    started = Event()
    original = orders.place_order
    seen = []

    def gated(*args, **kwargs):
        assert started.wait(3)
        return original(*args, **kwargs)

    async def observe(event, inbound):
        data = event["data"]
        if data["type"] == "tool_started" and data["tool"] == "place_order":
            started.set()
        if data["type"] == "tool_completed":
            with Session(engine) as db:
                receipt = db.get(Conversation, UUID(cid)).state["checkout"]["public"]["order_id"]
                assert db.get(Order, UUID(receipt))
            seen.append(data["trace"]["ok"])

    monkeypatch.setattr(orders, "place_order", gated)
    client.portal.call(wire, agent.auth, body("Yes", cid), observe)
    assert seen == [True] and not agent.script.histories


def test_stalled_first_send_does_not_start_checkout(client, agent, send, monkeypatch, engine):
    client.post("/api/cart/items", headers=agent.auth, json=ITEM)
    cid = send("Checkout")[-1]["result"]["conversation_id"]
    monkeypatch.setattr(stream, "SEND_TIMEOUT", 0.05)

    async def stalled(event, inbound):
        await asyncio.Event().wait()

    client.portal.call(wire, agent.auth, body("Yes", cid), stalled)
    assert not client.get("/api/orders", headers=agent.auth).json()
    with Session(engine) as db:
        row = db.get(Conversation, UUID(cid))
        assert row.turn_id is None and row.state["checkout"]["public"]["stage"] == "invalidated"


def test_stream_previews_do_not_grant_model_authority(client, agent, send):
    client.post("/api/cart/items", headers=agent.auth, json=ITEM)
    cid = send("Checkout")[-1]["result"]["conversation_id"]
    result = send("Change my budget to 300", cid=cid)[-1]["result"]
    assert result["approval"]["stage"] == "invalidated"
    assert send("Yes", cid=cid)[-1]["code"] == "no_pending_approval"
    assert send("Checkout", cid=cid)[-1]["code"] == "maximum_exceeded"
    assert not client.get("/api/orders", headers=agent.auth).json()
    assert not agent.script.histories


def test_safe_fields_malformed_uuid_and_address_responses(client, agent, send):
    from backend.app.agent.memory import safe_fields
    from .test_conversations import ROOT

    malformed = "not-a-valid-uuid-string-of-36-chars!"
    assert len(malformed) == 36
    cleaned = safe_fields({
        "id": malformed,
        "order_id": malformed,
        "confirmation_id": "must-be-dropped",
        "fingerprint": "must-be-dropped",
        "description": "must-be-dropped",
        "note": "postgresql://synth:pass@host/db",
    })
    assert "confirmation_id" not in cleaned and "fingerprint" not in cleaned and "description" not in cleaned
    assert cleaned["note"] == "[private content omitted]"
    assert cleaned["id"] == "[private content omitted]"

    created = client.post("/api/addresses", headers=agent.auth,
                          json={"address": "42 Secret Spice Lane", "city": "Bangalore"}).json()
    addr_id = created["id"]
    events = send("Show my addresses", Call("list_addresses", {}), DONE)
    final = events[-1]["result"]
    assert addr_id in final["response"] and "42 Secret Spice Lane" in final["response"]
    history = client.get(f"{ROOT}/{final['conversation_id']}", headers=agent.auth).json()["messages"]
    assert history[-1]["content"] == final["response"]
    rest = agent(Call("list_addresses", {}), DONE).json()
    assert rest["response"] == final["response"]
