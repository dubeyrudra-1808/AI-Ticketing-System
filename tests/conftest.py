import os
import uuid
from datetime import UTC, datetime
from urllib.parse import urlsplit

from pymongo.uri_parser import parse_uri

# The environment must be complete before anything imports app: the repo root may hold a .env with live credentials.
_base = os.environ.get("TEST_MONGODB_URL", "mongodb://localhost:27018")
_hosts = {host for host, _ in parse_uri(_base)["nodelist"]}
if not _hosts <= {"localhost", "127.0.0.1", "mongo"}:
    raise RuntimeError(f"Tests only run against a local MongoDB, not {sorted(_hosts)}")

os.environ.update(
    MONGODB_URL=urlsplit(_base)._replace(path=f"/ticketing_test_{uuid.uuid4().hex[:12]}").geturl(),
    SECRET_KEY="test-secret-key-at-least-32-characters-long",
    GEMINI_API_KEY="",
    SMTP_USER="",
    SMTP_PASSWORD="",
    DEMO_MODE="false",
    RUN_WORKER="false",
)

import bcrypt  # noqa: E402

_gensalt = bcrypt.gensalt
bcrypt.gensalt = lambda: _gensalt(rounds=4)  # the real cost factor would dominate the run time

import httpx  # noqa: E402
import pytest  # noqa: E402

from app.main import app  # noqa: E402
from app.models.database import close_mongo_connection, connect_to_mongo, get_database, mongodb  # noqa: E402
from app.routes.auth import login_attempts, reset_requests  # noqa: E402
from app.utils.security import create_access_token, get_password_hash  # noqa: E402

PASSWORD = "correct-horse-battery"
PASSWORD_HASH = get_password_hash(PASSWORD)


@pytest.fixture(scope="session")
async def _database():
    await connect_to_mongo()
    yield get_database()
    await mongodb.client.drop_database(mongodb.database.name)
    await close_mongo_connection()


@pytest.fixture
async def db(_database):
    for name in await _database.list_collection_names():
        await _database[name].delete_many({})
    login_attempts.clear()
    reset_requests.clear()
    return _database


@pytest.fixture
async def client(db):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as http:
        yield http


@pytest.fixture
def make_user(db):
    """await make_user("admin", skills=["python"]) -> (user document, auth headers). Password: PASSWORD."""

    async def make(role: str = "user", **extra):
        name = f"{role}-{uuid.uuid4().hex[:8]}"
        user = {
            "email": f"{name}@example.com",
            "username": name,
            "hashed_password": PASSWORD_HASH,
            "full_name": f"Test {role.title()}",
            "role": role,
            "skills": [],
            "is_active": True,
            "created_at": datetime.now(UTC),
            "updated_at": None,
            **extra,
        }
        user["_id"] = (await db.users.insert_one(user)).inserted_id
        return user, {"Authorization": f"Bearer {create_access_token(str(user['_id']))}"}

    return make
