"""Opt in only against a local disposable PostgreSQL database, never the app URL."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from time import monotonic
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateSchema, DropSchema

from backend.app.models.commerce import Confirmation, Order
from backend.app.models.user import Base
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
