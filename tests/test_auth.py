import asyncio
from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
import pytest
from conftest import PASSWORD

from app.config import settings
from app.services import auth_service as auth_module
from app.utils import rate_limit
from app.utils.rate_limit import RateLimiter

SIGNUP = {"email": "New.Person@example.com", "username": "newperson", "password": PASSWORD, "full_name": "New Person"}


def login(client, email, password=PASSWORD):
    return client.post("/api/auth/login", json={"email": email, "password": password})


async def test_signup_then_me_then_login(client, db):
    signup = await client.post("/api/auth/signup", json=SIGNUP)
    assert signup.status_code == 201
    body = signup.json()
    assert body["token_type"] == "bearer"
    assert body["user"]["email"] == "new.person@example.com"
    assert body["user"]["role"] == "user"
    assert "password" not in signup.text

    me = await client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    # MongoDB keeps milliseconds, the signup answer still has microseconds.
    assert me.json() | {"created_at": None} == body["user"] | {"created_at": None}
    assert (await login(client, "NEW.person@example.com")).status_code == 200
    assert "demo" not in await db.users.find_one({})


@pytest.mark.parametrize(
    "change",
    [
        {"email": "not-an-email"},
        {"username": "ab"},
        {"username": "   a   "},
        {"password": "short"},
        {"password": "x" * 129},
    ],
)
async def test_signup_rejects_bad_input(client, change):
    assert (await client.post("/api/auth/signup", json=SIGNUP | change)).status_code == 422


async def test_signup_cannot_choose_a_role(client):
    response = await client.post("/api/auth/signup", json=SIGNUP | {"role": "admin"})
    assert response.json()["user"]["role"] == "user"


async def test_duplicate_email_and_username(client):
    await client.post("/api/auth/signup", json=SIGNUP)
    same_email = await client.post("/api/auth/signup", json=SIGNUP | {"username": "other"})
    same_name = await client.post("/api/auth/signup", json=SIGNUP | {"email": "other@example.com"})
    assert (same_email.status_code, same_email.json()["detail"]) == (409, "Email already registered")
    assert (same_name.status_code, same_name.json()["detail"]) == (409, "Username already taken")


async def test_duplicate_of_an_old_mixed_case_row(client, make_user):
    await make_user(email="New.Person@example.com")
    assert (await client.post("/api/auth/signup", json=SIGNUP)).status_code == 409


async def test_duplicate_signup_race(client, db):
    responses = await asyncio.gather(*(client.post("/api/auth/signup", json=SIGNUP) for _ in range(5)))
    assert sorted(r.status_code for r in responses) == [201, 409, 409, 409, 409]
    assert await db.users.count_documents({}) == 1


async def test_signup_in_demo_mode_is_marked_demo(client, db, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    await client.post("/api/auth/signup", json=SIGNUP)
    assert (await db.users.find_one({}))["demo"] is True


async def test_wrong_password_and_unknown_email_look_the_same(client, make_user, monkeypatch):
    checks = []
    real = auth_module.verify_password
    monkeypatch.setattr(auth_module, "verify_password", lambda *args: checks.append(args) or real(*args))
    user, _ = await make_user()

    wrong = await login(client, user["email"], "wrong-password")
    unknown = await login(client, "nobody@example.com", "wrong-password")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    # Both paths pay for one bcrypt check of the same cost, so timing does not reveal who has an account.
    assert len(checks) == 2
    assert all(stored.startswith("$2b$04$") for _, stored in checks)


async def test_old_raw_bcrypt_password_still_works(client, make_user):
    raw = bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt()).decode()
    user, _ = await make_user(hashed_password=raw)
    assert (await login(client, user["email"])).status_code == 200
    assert (await login(client, user["email"], PASSWORD + "x")).status_code == 401


async def test_old_mixed_case_email_still_works(client, make_user):
    await make_user(email="Old.Timer@example.com")
    assert (await login(client, "Old.Timer@example.com")).status_code == 200


async def test_passwords_differ_beyond_72_bytes(client):
    await client.post("/api/auth/signup", json=SIGNUP | {"password": "a" * 100 + "b"})
    assert (await login(client, SIGNUP["email"], "a" * 100 + "b")).status_code == 200
    assert (await login(client, SIGNUP["email"], "a" * 100 + "c")).status_code == 401


async def test_login_is_blocked_after_five_failures(client, make_user):
    user, _ = await make_user()
    other, _ = await make_user()
    # In parallel, so a check-then-count limiter would let all eight through.
    guesses = await asyncio.gather(*(login(client, user["email"], f"guess-{i}") for i in range(8)))
    assert sorted(r.status_code for r in guesses) == [401] * 5 + [429] * 3
    assert (await login(client, user["email"].upper())).status_code == 429
    assert (await login(client, other["email"])).status_code == 200


async def test_successful_login_clears_the_failures(client, make_user):
    user, _ = await make_user()
    for _ in range(3):
        for _ in range(4):
            assert (await login(client, user["email"], "wrong-password")).status_code == 401
        assert (await login(client, user["email"])).status_code == 200


async def test_inactive_user(client, make_user):
    user, headers = await make_user(is_active=False)
    assert (await client.get("/api/auth/me", headers=headers)).status_code == 401
    assert (await login(client, user["email"])).status_code == 403
    assert (await login(client, user["email"], "wrong-password")).status_code == 401


def _tampered(sub, exp):
    header, _, signature = jwt.encode({"iat": 1, "sub": "f" * 24, "exp": exp}, settings.secret_key).split(".")
    payload = jwt.encode({"iat": 1, "sub": sub, "exp": exp}, "k" * 32).split(".")[1]
    return f"{header}.{payload}.{signature}"


@pytest.mark.parametrize(
    "forge",
    [
        _tampered,
        lambda sub, exp: jwt.encode(
            {"iat": 1, "sub": sub, "exp": datetime.now(UTC) - timedelta(seconds=1)}, settings.secret_key
        ),
        lambda sub, exp: jwt.encode({"iat": 1, "sub": sub, "exp": exp}, None, algorithm="none"),
        lambda sub, exp: jwt.encode({"iat": 1, "sub": sub, "exp": exp}, "another-key-that-is-32-characters-long"),
        lambda sub, exp: jwt.encode({"iat": 1, "sub": sub, "exp": exp}, settings.secret_key, algorithm="HS384"),
        lambda sub, exp: jwt.encode({"iat": 1, "sub": sub}, settings.secret_key),
        lambda sub, exp: jwt.encode({"iat": 1, "exp": exp}, settings.secret_key),
        lambda sub, exp: jwt.encode({"iat": 1, "sub": "someone@example.com", "exp": exp}, settings.secret_key),
        lambda sub, exp: "garbage",
    ],
    ids=["tampered", "expired", "alg-none", "other-key", "other-alg", "no-exp", "no-sub", "email-sub", "garbage"],
)
@pytest.mark.filterwarnings("ignore::jwt.InsecureKeyLengthWarning")
async def test_invalid_tokens_are_rejected(client, make_user, forge):
    user, good = await make_user()
    token = forge(str(user["_id"]), datetime.now(UTC) + timedelta(minutes=5))
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401
    assert (await client.get("/api/auth/me", headers=good)).status_code == 200


async def test_token_of_a_deleted_user_and_missing_token(client, db, make_user):
    user, headers = await make_user()
    await db.users.delete_one({"_id": user["_id"]})
    assert (await client.get("/api/auth/me", headers=headers)).status_code == 401
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_demo_login_only_exists_in_demo_mode(client, make_user, monkeypatch):
    await make_user("admin", email="admin@demo.example.com", demo=True)
    assert (await client.post("/api/auth/demo", json={"role": "admin"})).status_code == 404
    monkeypatch.setattr(settings, "demo_mode", True)
    response = await client.post("/api/auth/demo", json={"role": "admin"})
    assert response.status_code == 200
    assert response.json()["user"]["role"] == "admin"


def test_rate_limiter_window_slides(monkeypatch):
    now = 1000.0
    monkeypatch.setattr(rate_limit.time, "monotonic", lambda: now)
    limiter = RateLimiter(limit=2, window=60)
    assert limiter.allow("a")
    now += 30
    assert limiter.allow("a")
    assert not limiter.allow("a")
    assert limiter.allow("b")
    now += 30  # the first call is now exactly one window old, the second is not
    assert limiter.allow("a")
    assert not limiter.allow("a")


def test_rate_limiter_memory_is_bounded(monkeypatch):
    monkeypatch.setattr(rate_limit, "MAX_KEYS", 3)
    limiter = RateLimiter(limit=1, window=60)
    for key in "abcd":
        assert limiter.allow(key)
    assert len(limiter._hits) == 3
    assert not limiter.allow("d")
