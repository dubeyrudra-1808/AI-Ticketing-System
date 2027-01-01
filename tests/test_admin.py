from datetime import UTC, datetime, timedelta

import pytest

from app import cli
from app.config import settings
from app.routes.admin import OLD_FAILURE_NOTE


@pytest.mark.parametrize("role", ["user", "moderator"])
@pytest.mark.parametrize(
    ("method", "path"),
    [("GET", "/api/admin/users"), ("PATCH", "/api/admin/users/{id}"), ("POST", "/api/admin/rerun-ai")],
)
async def test_only_admins_reach_admin_routes(client, db, make_user, role, method, path):
    user, headers = await make_user(role)
    url = path.format(id=user["_id"])
    assert (await client.request(method, url, headers=headers, json={"role": "admin"})).status_code == 403
    assert (await client.request(method, url, json={"role": "admin"})).status_code == 401
    assert (await db.users.find_one({"_id": user["_id"]}))["role"] == role


async def test_list_users(client, make_user):
    admin, headers = await make_user("admin")
    user, _ = await make_user()
    response = await client.get("/api/admin/users", headers=headers)
    assert [u["id"] for u in response.json()] == [str(admin["_id"]), str(user["_id"])]
    assert "hashed_password" not in response.text


async def test_patch_changes_only_what_was_sent_and_applies_at_once(client, make_user):
    _, admin_headers = await make_user("admin")
    user, user_headers = await make_user(skills=["linux"])
    url = f"/api/admin/users/{user['_id']}"

    promoted = await client.patch(url, headers=admin_headers, json={"role": "admin"})
    assert promoted.status_code == 200
    assert (promoted.json()["role"], promoted.json()["skills"]) == ("admin", ["linux"])
    assert (await client.get("/api/admin/users", headers=user_headers)).status_code == 200

    skilled = await client.patch(url, headers=admin_headers, json={"skills": [" python ", "c++"]})
    assert (skilled.json()["role"], skilled.json()["skills"]) == ("admin", ["python", "c++"])

    off = await client.patch(url, headers=admin_headers, json={"is_active": False})
    assert off.json()["is_active"] is False
    assert (await client.get("/api/auth/me", headers=user_headers)).status_code == 401


async def test_patch_with_the_same_values_is_not_an_error(client, make_user):
    _, headers = await make_user("admin")
    user, _ = await make_user("moderator")
    response = await client.patch(f"/api/admin/users/{user['_id']}", headers=headers, json={"role": "moderator"})
    assert response.status_code == 200


@pytest.mark.parametrize("change", [{"role": "user"}, {"role": "moderator"}, {"is_active": False}])
async def test_admin_cannot_demote_or_deactivate_themselves(client, db, make_user, change):
    admin, headers = await make_user("admin")
    # An ObjectId in upper case is the same id, so comparing strings would miss it.
    for own_id in (str(admin["_id"]), str(admin["_id"]).upper()):
        assert (await client.patch(f"/api/admin/users/{own_id}", headers=headers, json=change)).status_code == 409
    assert await db.users.find_one({"_id": admin["_id"]}) | {"created_at": None} == admin | {"created_at": None}


async def test_admin_can_edit_their_own_skills(client, make_user):
    admin, headers = await make_user("admin")
    body = {"role": "admin", "skills": ["billing"], "is_active": True}
    response = await client.patch(f"/api/admin/users/{admin['_id']}", headers=headers, json=body)
    assert response.json()["skills"] == ["billing"]


async def test_patch_bad_input(client, make_user):
    _, headers = await make_user("admin")
    user, _ = await make_user()
    for missing in ("not-an-id", "f" * 24):
        response = await client.patch(f"/api/admin/users/{missing}", headers=headers, json={"role": "user"})
        assert response.status_code == 404
    for bad in ({"role": "root"}, {"skills": ["python", " "]}):
        response = await client.patch(f"/api/admin/users/{user['_id']}", headers=headers, json=bad)
        assert response.status_code == 422


async def test_users_are_read_only_in_demo_mode(client, make_user, monkeypatch):
    _, headers = await make_user("admin")
    user, _ = await make_user()
    monkeypatch.setattr(settings, "demo_mode", True)
    response = await client.patch(f"/api/admin/users/{user['_id']}", headers=headers, json={"role": "admin"})
    assert response.status_code == 403


async def test_rerun_requeues_only_tickets_the_ai_never_handled(client, db, make_user):
    _, headers = await make_user("admin")
    long_ago = datetime.now(UTC) - timedelta(days=1)

    def failed(review_state):
        return {"state": "failed", "attempts": 4, "run_at": long_ago, "error": "x", "review": {"state": review_state}}

    await db.tickets.insert_many(
        [
            {"_id": "failed", "status": "open", "triage": failed("pending")},
            {"_id": "old-row", "status": "in_progress", "ai_notes": OLD_FAILURE_NOTE},
            {"_id": "human-decided", "status": "open", "triage": failed("done")},
            {"_id": "failed-closed", "status": "closed", "triage": failed("pending")},
            {"_id": "old-resolved", "status": "resolved", "ai_notes": OLD_FAILURE_NOTE},
            {"_id": "old-fine", "status": "open", "ai_notes": "Restart the router"},
            {"_id": "running", "status": "open", "ai_notes": OLD_FAILURE_NOTE, "triage": {"state": "running"}},
        ]
    )
    response = await client.post("/api/admin/rerun-ai", headers=headers)
    assert response.json() == {"requeued": 2}

    queued = {t["_id"]: t["triage"] async for t in db.tickets.find({"triage.state": "queued"})}
    assert set(queued) == {"failed", "old-row"}
    for triage in queued.values():
        assert (triage["attempts"], triage["error"], triage["review"]) == (0, None, None)
        assert triage["run_at"] > long_ago
    assert (await client.post("/api/admin/rerun-ai", headers=headers)).json() == {"requeued": 0}


async def test_cli_creates_an_admin_who_can_log_in(client, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "a-long-password")
    await cli.create_admin("Boss@example.com", "boss")
    response = await client.post("/api/auth/login", json={"email": "boss@example.com", "password": "a-long-password"})
    assert response.json()["user"]["role"] == "admin"


async def test_cli_promotes_an_existing_user_and_keeps_the_password(db, make_user):
    user, _ = await make_user(is_active=False)
    await cli.create_admin(user["email"], "ignored")
    saved = await db.users.find_one({"_id": user["_id"]})
    assert (saved["role"], saved["is_active"]) == ("admin", True)
    assert saved["hashed_password"] == user["hashed_password"]
    assert saved["username"] == user["username"]


async def test_cli_never_prints_a_rejected_password(db, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "tiny")
    with pytest.raises(SystemExit) as stop:
        await cli.create_admin("boss@example.com", "boss")
    assert "password" in str(stop.value)
    assert "tiny" not in str(stop.value)
