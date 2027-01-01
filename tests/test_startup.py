import asyncio

import httpx
import pytest
from conftest import app
from pymongo import AsyncMongoClient

from app.config import Settings, settings
from app.main import ensure_secret_key, lifespan
from app.models import database
from app.services import triage_worker


@pytest.fixture
def own_connection(db, monkeypatch):
    """The lifespan opens and closes its own connection. Keep it away from the one the other tests use."""
    monkeypatch.setattr(database, "mongodb", database.MongoDB())


@pytest.mark.parametrize("key", ["", "too-short", "your-secret-key-change-in-production-make-it-very-long-and-secure"])
def test_unsafe_secret_key(monkeypatch, key):
    monkeypatch.setattr(settings, "secret_key", key)
    with pytest.raises(RuntimeError, match="secrets.token_urlsafe"):
        ensure_secret_key()

    monkeypatch.setattr(settings, "demo_mode", True)
    ensure_secret_key()
    assert len(settings.secret_key) >= 32
    assert settings.secret_key != key


def test_good_secret_key_is_kept(monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    before = settings.secret_key
    ensure_secret_key()
    assert settings.secret_key == before


async def test_app_does_not_start_with_the_placeholder_key(own_connection, monkeypatch):
    monkeypatch.setattr(settings, "secret_key", "your-secret-key-change-in-production-make-it-very-long-and-secure")
    with pytest.raises(RuntimeError, match="SECRET_KEY"):
        async with lifespan(app):
            pass


async def test_demo_mode_refuses_a_database_with_a_real_user(own_connection, db, make_user, monkeypatch):
    await make_user("user", demo=True)
    await make_user("admin")
    monkeypatch.setattr(settings, "demo_mode", True)
    with pytest.raises(RuntimeError, match="real users"):
        async with lifespan(app):
            pass
    assert await db.users.count_documents({}) == 2
    assert await db.tickets.count_documents({}) == 0


async def test_demo_mode_seeds_once_and_every_role_can_log_in(own_connection, db, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    async with lifespan(app):
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            for role in ("user", "moderator", "admin"):
                response = await client.post("/api/auth/demo", json={"role": role})
                assert response.json()["user"]["role"] == role
    tickets = await db.tickets.count_documents({})
    assert tickets > 0
    async with lifespan(app):
        pass
    assert await db.tickets.count_documents({}) == tickets


async def test_shutdown_lets_the_current_ticket_finish(own_connection, monkeypatch):
    steps = []

    async def worker(db, stop):
        await stop.wait()
        await asyncio.sleep(0.05)
        await db.command("ping")  # the connection must still be open
        steps.append("finished")

    monkeypatch.setattr(triage_worker, "run_forever", worker)
    monkeypatch.setattr(settings, "run_worker", True)
    async with lifespan(app):
        await asyncio.sleep(0)
        assert steps == []
    assert steps == ["finished"]


async def test_indexes_can_be_added_to_an_old_database(own_connection, db):
    """Rows from the first release: no ticket number, no triage, emails as typed."""
    await db.users.drop_indexes()
    await db.tickets.drop_indexes()
    await db.users.create_index("email", unique=True)
    await db.users.insert_many(
        [{"email": "A@example.com", "username": "a"}, {"email": "a@example.com", "username": "b"}]
    )
    await db.tickets.insert_many([{"title": "one", "description": "x"}, {"title": "two", "description": "y"}])

    async with lifespan(app):
        pass
    async with lifespan(app):  # every later start runs it again
        pass
    indexes = await db.tickets.index_information()
    assert indexes["ticket_text"]["weights"] == {"title": 3, "description": 1}
    assert not any(index.get("unique") for index in indexes.values())


async def test_health_ready_and_config(client):
    assert (await client.get("/health")).status_code == 200
    assert (await client.get("/ready")).status_code == 200
    config = (await client.get("/api/config")).json()
    assert config["ai_provider"] == "local"
    assert config["demo_mode"] is False
    assert set(config) == {"app_name", "demo_mode", "email_enabled", "ai_provider", "ai_model"}


async def test_ready_is_503_when_the_database_is_down_but_health_is_not(client, monkeypatch):
    down = database.MongoDB()
    monkeypatch.setattr(database, "mongodb", down)
    async with AsyncMongoClient("mongodb://localhost:1", serverSelectionTimeoutMS=100) as broken:
        down.database = broken.nothing
        assert (await client.get("/ready")).status_code == 503
        assert (await client.get("/health")).status_code == 200


async def test_cors_allows_bearer_calls_without_cookies(client):
    response = await client.options(
        "/api/tickets",
        headers={
            "Origin": "https://app.example.com",
            "Access-Control-Request-Method": "PATCH",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "*"
    assert "authorization" in response.headers["access-control-allow-headers"]
    assert "access-control-allow-credentials" not in response.headers


def test_partial_sla_hours_keep_the_other_defaults(monkeypatch):
    monkeypatch.setenv("SLA_HOURS", '{"urgent": 1}')
    assert Settings(_env_file=None).sla_hours == {"urgent": 1, "high": 8, "medium": 24, "low": 72}
