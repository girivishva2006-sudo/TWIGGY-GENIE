from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from backend.app.core.database import settings
from backend.app.core.rate_limit import RateLimiter, limiter


@pytest.fixture(autouse=True)
def reset_limiter():
    limiter.clear()
    yield
    limiter.clear()


def test_sliding_window():
    now = [100.0]
    gate = RateLimiter(clock=lambda: now[0])

    gate.check("login", "user-a", 2)
    gate.check("login", "user-a", 2)

    with pytest.raises(HTTPException) as exc:
        gate.check("login", "user-a", 2)

    assert exc.value.status_code == 429
    assert exc.value.headers["Retry-After"] == "60"

    now[0] += 60
    gate.check("login", "user-a", 2)


def test_independent_identities_and_scopes():
    gate = RateLimiter()

    gate.check("login", "user-a", 1)
    gate.check("login", "user-b", 1)
    gate.check("signup", "user-a", 1)

    with pytest.raises(HTTPException):
        gate.check("login", "user-a", 1)


def test_disabled_limit():
    gate = RateLimiter()

    for _ in range(100):
        gate.check("login", "user-a", 0)

    assert len(gate._entries) == 0


def test_bounded_memory_and_expiry():
    now = [100.0]
    gate = RateLimiter(max_keys=2, clock=lambda: now[0])

    gate.check("login", "a", 1)
    gate.check("login", "b", 1)

    with pytest.raises(HTTPException) as exc:
        gate.check("login", "c", 1)

    assert exc.value.status_code == 429
    assert len(gate._entries) == 2

    now[0] += 60
    gate.check("login", "c", 1)

    assert len(gate._entries) == 1


def test_concurrent_requests():
    gate = RateLimiter()

    def attempt(_):
        try:
            gate.check("login", "shared-user", 5)
            return True
        except HTTPException:
            return False

    with ThreadPoolExecutor(max_workers=10) as pool:
        results = list(pool.map(attempt, range(30)))

    assert sum(results) == 5


def test_evaluation_endpoint_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "eval_token_rpm", 2)

    payload = {
        "city": "Bangalore",
        "diet": "veg",
        "allergens": [],
    }

    for _ in range(2):
        assert client.post("/api/eval/token", json=payload).status_code == 200

    response = client.post("/api/eval/token", json=payload)

    assert response.status_code == 429
    assert int(response.headers["Retry-After"]) > 0


def test_login_endpoint_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "login_rpm", 2)

    payload = {
        "email": "missing@example.com",
        "password": "invalid-password",
    }

    for _ in range(2):
        assert client.post("/api/auth/login", json=payload).status_code == 401

    response = client.post("/api/auth/login", json=payload)

    assert response.status_code == 429


def test_signup_endpoint_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "signup_rpm", 1)

    payload = {
        "name": "Test User",
        "email": "test@example.com",
        "password": "synthetic-password",
        "city": "Bangalore",
        "diet": "veg",
        "allergens": [],
    }

    assert client.post("/api/auth/signup", json=payload).status_code == 201

    payload["email"] = "second@example.com"

    assert client.post("/api/auth/signup", json=payload).status_code == 429


def test_chat_and_stream_share_user_limit(client, monkeypatch):
    monkeypatch.setattr(settings, "chat_user_rpm", 1)
    monkeypatch.setattr(settings, "gemini_api_key", None)

    payload = {
        "city": "Bangalore",
        "diet": "veg",
        "allergens": [],
    }

    token = client.post("/api/eval/token", json=payload).json()["token"]
    headers = {"Authorization": f"Bearer {token}"}

    first = client.post(
        "/api/agent/chat",
        headers=headers,
        json={"message": "Hello"},
    )

    assert first.status_code == 503

    second = client.post(
        "/api/agent/chat/stream",
        headers=headers,
        json={"message": "Hello"},
    )

    assert second.status_code == 429
    assert "Retry-After" in second.headers
