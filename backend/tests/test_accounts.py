import secrets
from time import time
from uuid import uuid4

import jwt
import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import select
from sqlalchemy.orm import Session

from backend.app.core.database import settings
from backend.app.models.user import Base, User

PROFILE = {"city": "Bangalore", "diet": "veg", "allergens": ["peanut"], "budget": 500}
HOME = {"address": "12 Park Road", "city": "Pune", "latitude": 18.5, "longitude": 73.8}


def bearer(response):
    assert response.status_code in (200, 201), response.text
    assert set(response.json()) == {"token"}
    return {"Authorization": "Bearer " + response.json()["token"]}


def evaluation(client):
    return bearer(client.post("/api/eval/token", json=PROFILE))


def test_migration_matches_models(engine):
    with engine.connect() as conn:
        assert compare_metadata(MigrationContext.configure(conn), Base.metadata) == []


def test_auth(client, engine):
    credentials = {"email": "Test@Example.com", "password": secrets.token_urlsafe()}
    signup = dict(PROFILE, name="Test", **credentials)
    result = client.post("/api/auth/signup", json=signup)
    assert result.status_code == 201
    me = client.get("/api/auth/me", headers=bearer(result)).json()
    assert me["email"] == "test@example.com" and not me["is_eval"]
    assert not {"password", "password_hash"} & me.keys()
    with Session(engine) as db:
        assert db.scalar(select(User.password_hash)).startswith("$argon2id$")
    credentials["email"] = "test@example.com"
    assert client.post("/api/auth/signup", json={**signup, **credentials}).status_code == 409
    auth = bearer(client.post("/api/auth/login", json=credentials))
    assert client.get("/api/profile", headers=auth).json() == me
    credentials["password"] = secrets.token_hex(3)
    assert client.post("/api/auth/login", json=credentials).status_code == 401
    invalid = client.post("/api/auth/signup", json=dict(signup, email="bad"))
    assert invalid.status_code == 422 and signup["password"] not in invalid.text


def test_bearer_failures(client):
    auth = evaluation(client)
    subject = client.get("/api/auth/me", headers=auth).json()["id"]
    now = int(time())
    key = settings.jwt_secret.get_secret_value()
    payload = {"sub": subject, "iat": now - 120, "exp": now + 60}
    tokens = [
        "broken", "bad.jwt.token", jwt.encode(payload, secrets.token_urlsafe(48)),
        jwt.encode(dict(payload, exp=now - 60), key),
        jwt.encode(dict(payload, sub=str(uuid4())), key),
        jwt.encode({"sub": subject, "iat": now}, key),
    ]
    for headers in [{}, *[{"Authorization": "Bearer " + t} for t in tokens]]:
        result = client.get("/api/profile", headers=headers)
        assert result.status_code == 401 and result.headers["www-authenticate"] == "Bearer"


def test_eval_isolation_and_profile(client):
    first, other = evaluation(client), evaluation(client)
    me = client.get("/api/auth/me", headers=first).json()
    assert me["is_eval"] and me["email"] is None
    assert PROFILE.items() <= me.items()
    second = client.get("/api/profile", headers=other).json()
    assert second["id"] != me["id"]
    edits = {"diet": "eggetarian", "city": "Delhi", "budget": 250, "allergens": ["soy"]}
    assert client.patch("/api/profile", headers=first, json=edits).status_code == 200
    assert edits.items() <= client.get("/api/profile", headers=first).json().items()
    assert client.get("/api/profile", headers=other).json() == second
    for bad in ({"id": second["id"]}, {"is_eval": False}, {"name": None}, {}):
        assert client.patch("/api/profile", headers=first, json=bad).status_code == 422


@pytest.mark.parametrize("bad", [
    {"diet": "invalid"}, {"budget": 0}, {"budget": -1}, {"budget": True},
    {"allergens": ["unknown"]}, {"allergens": ["soy", "soy"]}, {"city": " "},
])
def test_profile_validation(client, bad):
    assert client.post("/api/eval/token", json={**PROFILE, **bad}).status_code == 422
    assert client.patch("/api/profile", headers=evaluation(client), json=bad).status_code == 422


def test_addresses(client):
    owner, other = evaluation(client), evaluation(client)
    url = "/api/addresses"
    assert client.get(url).status_code == 401
    for bad in ({"latitude": 91}, {"longitude": -181}, {"address": " "}, {"user_id": str(uuid4())}):
        assert client.post(url, headers=owner, json={**HOME, **bad}).status_code == 422
    result = client.post(url, headers=owner, json=HOME)
    assert result.status_code == 201
    item = result.json()
    path = url + "/" + item["id"]
    assert client.get(url, headers=other).json() == []
    edits = {"address": "45 Park Road", "latitude": None}
    assert client.patch(path, headers=other, json=edits).status_code == 404
    assert client.delete(path, headers=other).status_code == 404
    assert client.get(url, headers=owner).json() == [item]
    assert client.patch(path, headers=owner, json=edits).status_code == 200
    assert edits.items() <= client.get(url, headers=owner).json()[0].items()
    assert client.delete(path, headers=owner).status_code == 204
    assert client.get(url, headers=owner).json() == []
