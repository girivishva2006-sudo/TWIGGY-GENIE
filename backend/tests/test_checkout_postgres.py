"""Opt in only against a local disposable PostgreSQL database, never the app URL."""
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier, Event
from time import monotonic, sleep
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app.agent import approval, conversations
from backend.app.models.commerce import Confirmation, Order
from backend.app.models.conversation import Conversation, Message
from backend.app.models.user import Base, User
from backend.app.schemas.agent import ChatRequest
from backend.app.services import orders
from .test_agent import CHAT, ITEM, agent, catalog
from .test_stream import STREAM, body


@pytest.fixture
def engine():
    if os.getenv("TWIGGY_TEST_PG") != "1":
        pytest.skip("Requires disposable local twiggy_disposable_test and TWIGGY_TEST_PG=1")
    schema = "checkout_test_" + uuid4().hex
    db = create_engine("postgresql+psycopg://127.0.0.1:5432/twiggy_disposable_test",
                       connect_args={"hostaddr": "127.0.0.1", "connect_timeout": 5,
                                     "options": f"-csearch_path={schema} -clock_timeout=15000"},
                       hide_parameters=True)
    try:
        with db.begin() as conn:
            if conn.scalar(text("SELECT current_database()")) != "twiggy_disposable_test":
                pytest.fail("Not the disposable test database")
            conn.execute(CreateSchema(schema))
            Base.metadata.create_all(conn)
        try:
            yield db
        finally:
            with db.begin() as conn:
                conn.execute(DropSchema(schema, cascade=True))
    finally:
        db.dispose()


def test_postgres_competing_approvals(agent, client, engine, monkeypatch):
    client.post("/api/cart/items", headers=agent.auth, json=ITEM).raise_for_status()
    cid = agent(message="Checkout").json()["conversation_id"]
    with Session(engine) as db:
        token = db.scalar(select(Confirmation.id).where(Confirmation.active))

    locked, release = Event(), Event()
    original = orders.place_order
    holder = []

    def gated(db, user, data, **kwargs):
        if kwargs.get("validate"):  # agent holds both conversation and owner rows
            holder.append(db.scalar(text("SELECT pg_backend_pid()")))
            locked.set()
            assert release.wait(12)
        return original(db, user, data, **kwargs)

    monkeypatch.setattr(orders, "place_order", gated)
    with ThreadPoolExecutor(3) as pool:
        def post(path, payload):
            return pool.submit(client.post, path, headers=agent.auth, json=payload)

        first = post(CHAT, body("Yes", cid))
        try:
            assert locked.wait(5)
            stream = post(STREAM, body("Yes", cid))
            direct = post("/api/orders/place", {"confirmation_id": str(token)})
            # Prove real lock contention, not just sequential replay after commit.
            with engine.connect() as conn:
                deadline = monotonic() + 8
                while conn.scalar(text(
                    "SELECT count(*) FROM pg_stat_activity WHERE :pid = ANY(pg_blocking_pids(pid))"
                ), {"pid": holder[0]}) < 2:
                    assert monotonic() < deadline, "Both competing sessions must block"
                    conn.commit()  # refresh the statistics snapshot
        finally:
            release.set()
        receipt = first.result().json()["approval"]
        assert receipt["stage"] == "completed"
        assert direct.result().status_code == 409
        other = stream.result()
        assert other.status_code == 409 or (other.status_code == 200 and "already_completed" in other.text)

    with Session(engine) as db:
        rows = db.scalars(select(Order)).all()
        assert len(rows) == 1 and str(rows[0].id) == receipt["order_id"]
        assert rows[0].confirmation_id == token and not db.get(Confirmation, token).active
    assert not client.get("/api/cart", headers=agent.auth).json()["items"]
    assert not agent.script.histories


def test_postgres_concurrent_conversation_recency(agent, client, engine, monkeypatch):
    with Session(engine) as db:
        assert db.scalar(text("SHOW transaction_isolation")) == "read committed"
        owner = db.execute(select(User.id).where(User.is_eval)).scalar_one()

    # Local commands reserve two real turns without a provider or an open transaction.
    a, _, reply_a = conversations.begin(owner, ChatRequest(message="No"))
    b, _, reply_b = conversations.begin(owner, ChatRequest(message="No thanks"))
    ids = [a.conversation_id, b.conversation_id]
    assert ids[0] != ids[1]
    with Session(engine) as db:
        rows = [db.get(Conversation, cid) for cid in ids]
        assert [row.turn_id for row in rows] == [a.turn_id, b.turn_id]
        assert all(row.reserved_until is not None for row in rows)
        baseline = max(row.updated_at for row in rows)

    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return baseline.astimezone(UTC)

    monkeypatch.setattr(conversations, "datetime", FrozenClock)
    allocate = conversations.next_activity_timestamp
    locked, waiting, release = Event(), Event(), Event()
    pids = []

    def gated(db, user_id):
        pids.append(db.scalar(text("SELECT pg_backend_pid()")))
        if locked.is_set():
            waiting.set()
            return allocate(db, user_id)
        stamp = allocate(db, user_id)
        locked.set()
        assert release.wait(12), "First completion was not released"
        return stamp

    monkeypatch.setattr(conversations, "next_activity_timestamp", gated)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(conversations.finish, owner, a, reply_a)
        try:
            assert locked.wait(5), "First completion did not allocate a timestamp"
            second = pool.submit(conversations.finish, owner, b, reply_b)
            assert waiting.wait(5), "Second completion did not reach the owner lock"
            assert pids[0] != pids[1]
            with engine.connect() as conn:
                deadline = monotonic() + 5
                while not conn.scalar(text("SELECT :a = ANY(pg_blocking_pids(:b))"),
                                      {"a": pids[0], "b": pids[1]}):
                    assert monotonic() < deadline, "Second completion did not block on first"
                    sleep(0.02)
        finally:
            release.set()
        first.result(timeout=10)
        second.result(timeout=10)

    with Session(engine) as db:
        for n, (turn, reply) in enumerate(((a, reply_a), (b, reply_b)), 1):
            row = db.get(Conversation, turn.conversation_id)
            assert row.updated_at == baseline + timedelta(microseconds=n)
            assert row.turn_id is None and row.reserved_until is None
            messages = db.scalars(select(Message).where(Message.conversation_id == row.id)
                                  .order_by(Message.sequence)).all()
            assert [(m.sequence, m.role, m.content) for m in messages] == [
                (1, "user", turn.message), (2, "assistant", reply.response),
            ]
    listed = client.get("/api/agent/conversations", headers=agent.auth).raise_for_status().json()
    assert [row["id"] for row in listed] == [str(cid) for cid in reversed(ids)]
    assert not agent.script.histories


def test_postgres_concurrent_new_checkout_previews(agent, client, engine, monkeypatch):
    client.post("/api/cart/items", headers=agent.auth, json=ITEM).raise_for_status()
    handle = approval.handle
    inserted = Barrier(2, timeout=8)
    pids, sqlstates = [], []

    def after_insert(db, owner, policy, state, cmd, events=None):
        # Both non-streaming claims have flushed their INSERTs. Do not take any
        # test locks or synchronize again once the real owner lock is requested.
        assert cmd.kind == "preview" and events is None
        pids.append(db.scalar(text("SELECT pg_backend_pid()")))
        inserted.wait()
        try:
            return handle(db, owner, policy, state, cmd, events)
        except DBAPIError as exc:
            # converse() converts storage errors to 503; preserve the server code.
            sqlstates.append(exc.orig.sqlstate)
            raise

    monkeypatch.setattr(approval, "handle", after_insert)
    with ThreadPoolExecutor(2) as pool:
        requests = [pool.submit(client.post, CHAT, headers=agent.auth, json=body("Checkout"))
                    for _ in range(2)]
        responses = [request.result(timeout=30) for request in requests]
    assert len(set(pids)) == 2
    assert not agent.script.histories
    statuses = sorted(response.status_code for response in responses)
    assert statuses == [200, 200] and not sqlstates, (statuses, sqlstates)
    assert all(response.json()["approval"]["stage"] == "awaiting_approval" for response in responses)
    assert len({response.json()["conversation_id"] for response in responses}) == 2
