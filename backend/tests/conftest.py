import os
import secrets

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from alembic.config import Config
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

# Override environment before app import. Never use a live DB in tests.
os.environ["DATABASE_URL"] = "postgresql+psycopg://localhost/unused"
os.environ["JWT_SECRET"] = secrets.token_urlsafe(48)
os.environ["TOKEN_MINUTES"] = "60"
os.environ["GEMINI_API_KEY"] = ""
os.environ["GEMINI_MODEL"] = "gemini-3.5-flash-lite"
os.environ["MCP_ALLOWED_HOSTS"] = '["localhost:8000"]'
os.environ["MCP_ALLOWED_ORIGINS"] = '["http://localhost:8000"]'

from backend.app.core import database
from backend.app.main import app


@pytest.fixture
def engine():
    db = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})

    @event.listens_for(db, "connect")
    def enable_foreign_keys(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    scripts = ScriptDirectory.from_config(Config("alembic.ini"))
    with db.begin() as conn, Operations.context(MigrationContext.configure(conn)):
        for revision in reversed(list(scripts.walk_revisions())):
            revision.module.upgrade()
    yield db
    db.dispose()


@pytest.fixture
def client(engine, monkeypatch):
    # Both REST authentication and worker-scoped MCP sessions use this isolated factory.
    monkeypatch.setattr(database, "SessionLocal", sessionmaker(engine, expire_on_commit=False))
    with TestClient(app) as test_client:
        yield test_client
