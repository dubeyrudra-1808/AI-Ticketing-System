import re
from datetime import UTC, datetime, timedelta

import jwt
import pytest
from conftest import PASSWORD

from app import cli
from app.config import settings
from app.services import email_service
from app.utils.security import create_access_token, create_reset_token

NEW = "a-brand-new-password"


@pytest.fixture
def outbox(monkeypatch):
    sent = []
    monkeypatch.setattr(settings, "smtp_user", "user")
    monkeypatch.setattr(settings, "smtp_password", "password")
    monkeypatch.setattr(settings, "public_url", "https://help.example.com/")
    monkeypatch.setattr(email_service, "_send", sent.append)
    return sent


async def login(client, user, password):
    return await client.post("/api/auth/login", json={"email": user["email"], "password": password})


async def ask_for_link(client, outbox, user) -> str:
    response = await client.post("/api/auth/forgot-password", json={"email": user["email"]})
    assert response.status_code == 202
    return re.search(r"https://help\.example\.com/reset-password\?token=([\w.-]+)", outbox[-1].get_content())[1]


async def test_change_password_ends_other_sessions(db, client, make_user):
    user, _ = await make_user()
    yesterday = {"iat": datetime.now(UTC) - timedelta(hours=1)}
    old = {"Authorization": f"Bearer {token_from(user, **yesterday)}"}
    assert (await client.get("/api/auth/me", headers=old)).status_code == 200

    body = {"current_password": PASSWORD, "new_password": NEW}
    response = await client.post("/api/auth/change-password", json=body, headers=old)
    assert response.status_code == 200
    new = {"Authorization": f"Bearer {response.json()['access_token']}"}
    assert (await client.get("/api/auth/me", headers=old)).status_code == 401
    assert (await client.get("/api/auth/me", headers=new)).status_code == 200
    assert (await login(client, user, PASSWORD)).status_code == 401
    assert (await login(client, user, NEW)).status_code == 200


def token_from(user, **claims):
    payload = {"sub": str(user["_id"]), "exp": datetime.now(UTC) + timedelta(hours=1), **claims}
    return jwt.encode(payload, settings.secret_key, algorithm=settings.algorithm)


async def test_change_password_needs_the_current_one_and_limits_guesses(client, make_user):
    user, headers = await make_user()
    body = {"current_password": "wrong", "new_password": NEW}
    codes = [(await client.post("/api/auth/change-password", json=body, headers=headers)).status_code for _ in range(6)]
    assert codes == [400] * 5 + [429]
    assert (await login(client, user, PASSWORD)).status_code == 200


async def test_reset_link_works_once(client, make_user, outbox):
    user, _ = await make_user()
    token = await ask_for_link(client, outbox, user)
    assert outbox[-1]["To"] == user["email"]
    body = {"token": token, "new_password": NEW}
    response = await client.post("/api/auth/reset-password", json=body)
    assert response.status_code == 200
    assert response.json()["user"]["email"] == user["email"]
    assert (await client.post("/api/auth/reset-password", json=body)).status_code == 400
    assert (await login(client, user, NEW)).status_code == 200


async def test_reset_refuses_every_other_token(client, make_user, monkeypatch):
    user, _ = await make_user()
    other, _ = await make_user()
    gone, _ = await make_user(is_active=False)
    bad = [
        create_access_token(str(user["_id"])),
        create_reset_token(str(user["_id"]), other["hashed_password"] + "x"),
        create_reset_token(str(gone["_id"]), gone["hashed_password"]),
        create_reset_token("f" * 24, user["hashed_password"]),
        "nonsense",
        "",
    ]
    for token in bad:
        response = await client.post("/api/auth/reset-password", json={"token": token, "new_password": NEW})
        assert response.status_code == 400, token
    assert (await login(client, user, PASSWORD)).status_code == 200


async def test_a_reset_token_is_not_a_session(client, make_user):
    user, _ = await make_user()
    token = create_reset_token(str(user["_id"]), user["hashed_password"])
    assert (await client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})).status_code == 401


async def test_forgot_password_does_not_reveal_accounts_and_is_limited(client, make_user, outbox):
    user, _ = await make_user()
    gone, _ = await make_user(is_active=False)
    answers = set()
    for email in (user["email"], gone["email"], "nobody@example.com"):
        response = await client.post("/api/auth/forgot-password", json={"email": email})
        answers.add((response.status_code, response.text))
    assert len(answers) == 1
    assert [m["To"] for m in outbox] == [user["email"]]
    for _ in range(5):
        await client.post("/api/auth/forgot-password", json={"email": user["email"]})
    assert len(outbox) == 3


async def test_demo_mode_sends_no_email_and_keeps_passwords(client, make_user, outbox, monkeypatch):
    monkeypatch.setattr(settings, "demo_mode", True)
    user, headers = await make_user(demo=True)
    await client.post("/api/auth/forgot-password", json={"email": user["email"]})
    assert outbox == []
    assert (await client.get("/api/config")).json()["email_enabled"] is False
    body = {"current_password": PASSWORD, "new_password": NEW}
    assert (await client.post("/api/auth/change-password", json=body, headers=headers)).status_code == 403


async def test_cli_sets_a_new_password(client, make_user, monkeypatch):
    user, _ = await make_user("admin")
    monkeypatch.setenv("ADMIN_PASSWORD", NEW)
    assert NEW not in await cli.reset_password(user["email"])
    assert (await login(client, user, NEW)).status_code == 200
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    with pytest.raises(SystemExit):
        await cli.reset_password(user["email"])


# --- who hears about what ---


async def test_people_are_told_about_replies_and_endings_but_not_notes(client, make_user, outbox):
    customer, as_customer = await make_user()
    agent, as_agent = await make_user("moderator")
    ticket = {"title": "Printer", "description": "It is on fire"}
    path = f"/api/tickets/{(await client.post('/api/tickets', json=ticket, headers=as_customer)).json()['id']}"

    async def say(body, headers, **extra):
        response = await client.post(f"{path}/comments", json={"body": body, **extra}, headers=headers)
        assert response.status_code == 201

    await say("Anybody there?", as_customer)
    assert outbox == [], "nobody is assigned yet"
    await client.patch(path, json={"assigned_to": str(agent["_id"])}, headers=as_agent)
    await say("Customer is difficult", as_agent, internal=True)
    assert outbox == [], "notes stay inside, and nobody hears about their own action"

    await say("Use <b>water</b>", as_agent)
    await say("Thanks", as_customer)
    await client.patch(path, json={"status": "resolved"}, headers=as_agent)
    await client.patch(path, json={"status": "resolved"}, headers=as_agent)
    assert [(m["To"], m["Subject"]) for m in outbox] == [
        (customer["email"], "New reply: Printer"),
        (agent["email"], "New reply: Printer"),
        (customer["email"], "Ticket resolved: Printer"),
    ]
    html = outbox[0].get_content()
    assert "&lt;b&gt;water&lt;/b&gt;" in html
    assert f'href="https://help.example.com{path.removeprefix("/api")}"' in html
    assert "difficult" not in "".join(m.get_content() for m in outbox)
