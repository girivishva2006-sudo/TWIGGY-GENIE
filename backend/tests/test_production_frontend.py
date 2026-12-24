from pathlib import Path

import pytest

from backend.app.main import frontend_dist


pytestmark = pytest.mark.skipif(
    not (frontend_dist / "index.html").is_file(),
    reason="Production frontend build is unavailable",
)


def test_frontend_homepage(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert response.headers["cache-control"] == "no-cache"
    assert response.content == (frontend_dist / "index.html").read_bytes()


@pytest.mark.parametrize(
    "path",
    ["/login", "/signup", "/workspace", "/profile"],
)
def test_frontend_route_refresh(client, path):
    response = client.get(path)
    assert response.status_code == 200
    assert response.content == (frontend_dist / "index.html").read_bytes()


def test_frontend_static_assets(client):
    assets = list((frontend_dist / "assets").glob("*.js"))
    assert assets

    asset = assets[0]
    response = client.get(f"/assets/{asset.name}")

    assert response.status_code == 200
    assert "javascript" in response.headers["content-type"]
    assert response.content == asset.read_bytes()


def test_missing_resources(client):
    for path in [
        "/assets/missing.js",
        "/missing.css",
        "/api/nonexistent",
        "/mcp/nonexistent",
        "/health/nonexistent",
    ]:
        response = client.get(path)
        assert response.status_code == 404, path
        assert "text/html" not in response.headers["content-type"]


def test_backend_route_isolation(client):
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}

    response = client.get("/api/auth/me")
    assert response.status_code == 401

    response = client.post("/mcp", json={})
    assert response.status_code == 401


def test_frontend_directory_traversal(client):
    for path in [
        "/%2e%2e/%2e%2e/.env",
        "/%2e%2e/%2e%2e/requirements.txt",
        "/assets/%2e%2e/%2e%2e/.env",
    ]:
        response = client.get(path)
        assert response.status_code in {400, 404}, path
