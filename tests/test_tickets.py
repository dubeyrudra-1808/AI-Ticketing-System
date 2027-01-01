"""Ticket API: who sees what, who may change what, conversation, human review, search."""

import asyncio
import smtplib
from datetime import UTC, datetime, timedelta

import pytest

from app.config import settings
from app.models.ticket import new_triage
from app.services import ticket_service
from app.services.ai_service import ai_service

SUGGESTION = {"priority": "high", "ticket_type": "bug", "required_skills": ["python"], "notes": "Check the logs"}


def triage_doc(reason="low_confidence", state="pending", suggestion=SUGGESTION, **fields):
    review = {"reason": reason, "state": state, "agreed": None, "reviewer_id": None, "reviewed_at": None}
    return new_triage(datetime.now(UTC)) | {
        "state": "done",
        "attempts": 1,
        "model": "model-a",
        "confidence": 0.7,
        "suggestion": suggestion,
        "decision": "review",
        "review": review if reason else None,
        **fields,
    }


async def add_ticket(db, **fields):
    ticket = {
        "number": await ticket_service.reserve_numbers(db),
        "title": "Export fails",
        "description": "The export button does nothing.",
        "status": "open",
        "priority": "medium",
        "ticket_type": None,
        "required_skills": [],
        "ai_notes": None,
        "created_by": "0" * 24,
        "assigned_to": None,
        "created_at": datetime.now(UTC),
        "updated_at": None,
        "first_response_at": None,
        "resolved_at": None,
        "sla_due_at": datetime.now(UTC) + timedelta(hours=24),
        "triage": triage_doc(),
        **fields,
    }
    return str((await db.tickets.insert_one(ticket)).inserted_id)


def titles(response):
    assert response.status_code == 200, response.text
    return [t["title"] for t in response.json()["items"]]


# --- create and read ---


async def test_create_returns_at_once_with_a_queued_job(db, client, make_user):
    user, headers = await make_user()
    response = await client.post(
        "/api/tickets", json={"title": "  Cannot log in ", "description": "It says no."}, headers=headers
    )
    assert response.status_code == 201
    body = response.json()
    assert (body["number"], body["title"], body["status"], body["priority"]) == (1, "Cannot log in", "open", "medium")
    assert (body["created_by"], body["created_by_name"]) == (str(user["_id"]), user["full_name"])
    assert datetime.fromisoformat(body["created_at"]).tzinfo is not None
    stored = await db.tickets.find_one({})
    assert (stored["triage"]["state"], stored["triage"]["attempts"]) == ("queued", 0)
    assert "demo" not in stored
    assert await db.events.count_documents({"ticket_id": body["id"], "kind": "created"}) == 1


async def test_numbers_are_unique_under_concurrency(db):
    numbers = await asyncio.gather(*(ticket_service.reserve_numbers(db) for _ in range(30)))
    assert sorted(numbers) == list(range(1, 31))


@pytest.mark.parametrize(
    "body",
    [
        {"title": "ab", "description": "x"},
        {"title": "   a   ", "description": "x"},
        {"title": "abc", "description": "  "},
        {"title": "a" * 201, "description": "x"},
        {"title": "abc", "description": "x" * 10_001},
    ],
)
async def test_create_rejects_bad_sizes(client, make_user, body):
    _, headers = await make_user()
    assert (await client.post("/api/tickets", json=body, headers=headers)).status_code == 422


async def test_create_is_limited_per_user(client, make_user):
    _, headers = await make_user()
    _, other = await make_user()
    body = {"title": "Help", "description": "x"}
    codes = [(await client.post("/api/tickets", json=body, headers=headers)).status_code for _ in range(21)]
    assert codes == [201] * 20 + [429]
    assert (await client.post("/api/tickets", json=body, headers=other)).status_code == 201


async def test_customer_never_sees_internal_data(db, client, make_user):
    user, headers = await make_user()
    _, moderator = await make_user("moderator")
    ticket_id = await add_ticket(
        db, created_by=str(user["_id"]), ai_notes="secret note", required_skills=["python"], ticket_type="bug"
    )
    for internal in (True, False):
        comment = {"body": f"internal={internal}", "internal": internal}
        await client.post(f"/api/tickets/{ticket_id}/comments", json=comment, headers=moderator)
    await client.patch(f"/api/tickets/{ticket_id}", json={"status": "in_progress"}, headers=moderator)

    detail = (await client.get(f"/api/tickets/{ticket_id}", headers=headers)).json()
    listed = (await client.get("/api/tickets", headers=headers)).json()["items"][0]
    for ticket in (detail, listed):
        assert (ticket["triage"], ticket["ai_notes"], ticket["required_skills"]) == (None, None, [])
    assert [c["body"] for c in detail["comments"]] == ["internal=False"]
    assert detail["events"] == []

    staff_view = (await client.get(f"/api/tickets/{ticket_id}", headers=moderator)).json()
    assert len(staff_view["comments"]) == 2
    assert staff_view["ai_notes"] == "secret note"
    assert staff_view["triage"]["suggestion"] == SUGGESTION
    assert staff_view["events"][0]["data"] == {"from": "open", "to": "in_progress"}


async def test_someone_elses_ticket_does_not_exist(db, client, make_user):
    _, stranger = await make_user()
    ticket_id = await add_ticket(db)
    calls = [
        client.get(f"/api/tickets/{ticket_id}", headers=stranger),
        client.post(f"/api/tickets/{ticket_id}/comments", json={"body": "hi"}, headers=stranger),
        client.post(f"/api/tickets/{ticket_id}/comments", json={"body": "hi", "internal": True}, headers=stranger),
        client.get("/api/tickets/not-an-id", headers=stranger),
        client.get(f"/api/tickets/{'f' * 24}", headers=stranger),
    ]
    assert [(await call).status_code for call in calls] == [404] * 5
    assert titles(await client.get("/api/tickets", headers=stranger)) == []


async def test_staff_endpoints_reject_customers(db, client, make_user):
    user, headers = await make_user()
    path = f"/api/tickets/{await add_ticket(db, created_by=str(user['_id']))}"
    calls = [
        client.patch(path, json={"status": "closed"}, headers=headers),
        client.post(f"{path}/review", json={"priority": "low", "ticket_type": "bug"}, headers=headers),
        client.get(f"{path}/similar", headers=headers),
        client.post(f"{path}/draft-reply", headers=headers),
        client.get("/api/staff", headers=headers),
        client.get("/api/tickets?review=pending", headers=headers),
    ]
    assert [(await call).status_code for call in calls] == [403] * 6


async def test_old_ticket_rows_load_list_and_can_be_worked_on(db, client, make_user):
    user, headers = await make_user()
    _, admin = await make_user("admin")
    row = {
        "title": "Old ticket",
        "description": "From before the queue",
        "status": "open",
        "priority": "high",
        "ticket_type": "support",
        "required_skills": ["general"],
        "ai_notes": "old note",
        "created_by": str(user["_id"]),
        "assigned_to": None,
        "created_at": datetime(2025, 7, 1, tzinfo=UTC),
        "updated_at": None,
    }
    ticket_id = str((await db.tickets.insert_one(row)).inserted_id)
    for who in (headers, admin):
        for sort in ("newest", "sla"):
            assert titles(await client.get(f"/api/tickets?sort={sort}", headers=who)) == ["Old ticket"]
    detail = (await client.get(f"/api/tickets/{ticket_id}", headers=admin)).json()
    assert (detail["number"], detail["triage"], detail["sla_breached"]) == (None, None, False)

    patched = await client.patch(f"/api/tickets/{ticket_id}", json={"priority": "low"}, headers=admin)
    assert (patched.status_code, patched.json()["triage"]) == (200, None)
    reviewed = await client.post(
        f"/api/tickets/{ticket_id}/review", json={"priority": "low", "ticket_type": "bug"}, headers=admin
    )
    review = reviewed.json()["triage"]["review"]
    assert (review["reason"], review["state"], review["agreed"]) == ("voluntary", "done", None)


# --- list ---


async def test_list_scope_by_role(db, client, make_user):
    user, customer = await make_user()
    moderator, moderator_headers = await make_user("moderator")
    _, admin = await make_user("admin")
    await add_ticket(db, title="own", created_by=str(user["_id"]), assigned_to="1" * 24)
    await add_ticket(db, title="mine", assigned_to=str(moderator["_id"]))
    await add_ticket(db, title="free")
    assert titles(await client.get("/api/tickets", headers=customer)) == ["own"]
    assert titles(await client.get("/api/tickets", headers=moderator_headers)) == ["free", "mine"]
    assert titles(await client.get("/api/tickets?assigned=me", headers=moderator_headers)) == ["mine"]
    assert titles(await client.get("/api/tickets?assigned=none", headers=moderator_headers)) == ["free"]
    assert titles(await client.get("/api/tickets", headers=admin)) == ["free", "mine", "own"]


async def test_filters_and_pages(db, client, make_user):
    _, admin = await make_user("admin")
    for i in range(5):
        await add_ticket(db, title=f"t{i}", priority="low" if i % 2 else "urgent", ticket_type="bug")
    page = (await client.get("/api/tickets?priority=urgent&ticket_type=bug&page=2&page_size=2", headers=admin)).json()
    assert ([t["title"] for t in page["items"]], page["total"], page["page"], page["page_size"]) == (["t0"], 3, 2, 2)
    for bad in ("page_size=101", "page=0", "status=nope", "assigned=you", "sort=random"):
        assert (await client.get(f"/api/tickets?{bad}", headers=admin)).status_code == 422


async def test_sla_sort_puts_running_clocks_first(db, client, make_user):
    _, admin = await make_user("admin")
    now = datetime.now(UTC)
    await add_ticket(db, title="later", sla_due_at=now + timedelta(hours=9))
    await add_ticket(db, title="late", sla_due_at=now - timedelta(hours=1))
    await add_ticket(db, title="no sla", sla_due_at=None)
    await add_ticket(db, title="done", sla_due_at=now - timedelta(hours=9), status="resolved", resolved_at=now)
    response = await client.get("/api/tickets?sort=sla", headers=admin)
    assert titles(response) == ["late", "later", "no sla", "done"]
    assert [t["sla_breached"] for t in response.json()["items"]] == [True, False, False, True]


async def test_review_queue_is_ordered_by_suggested_priority(db, client, make_user):
    _, moderator = await make_user("moderator")
    for priority in ("low", "urgent", "medium"):
        await add_ticket(db, title=priority, triage=triage_doc(suggestion={**SUGGESTION, "priority": priority}))
    await add_ticket(db, title="failed", triage=triage_doc("failed", suggestion=None, state="pending"))
    await add_ticket(db, title="reviewed", triage=triage_doc(state="done"))
    response = await client.get("/api/tickets?review=pending", headers=moderator)
    assert titles(response) == ["failed", "urgent", "medium", "low"]


@pytest.mark.parametrize(
    ("q", "found"),
    [
        (".*", []),
        ("(", ["Crash (again"]),
        ("c++", ["C++ build"]),
        ("[a-z", []),
        ("\\", []),
        ("$where", []),
        ("AGAIN", ["Crash (again"]),
        ("#2", ["C++ build"]),
        ("9" * 200, []),
    ],
)
async def test_search_takes_text_literally(db, client, make_user, q, found):
    _, admin = await make_user("admin")
    await add_ticket(db, title="Crash (again", description="one")
    await add_ticket(db, title="C++ build", description="two")
    assert titles(await client.get("/api/tickets", params={"q": q}, headers=admin)) == found


# --- change ---


async def test_resolving_and_reopening_moves_the_clock(db, client, make_user):
    _, admin = await make_user("admin")
    path = f"/api/tickets/{await add_ticket(db)}"
    resolved = (await client.patch(path, json={"status": "resolved"}, headers=admin)).json()
    assert resolved["resolved_at"]
    closed = (await client.patch(path, json={"status": "closed"}, headers=admin)).json()
    assert closed["resolved_at"] == resolved["resolved_at"]
    reopened = (await client.patch(path, json={"status": "in_progress"}, headers=admin)).json()
    assert reopened["resolved_at"] is None
    assert [e["kind"] for e in reopened["events"]] == ["status_changed"] * 3


async def test_priority_change_moves_the_deadline(db, client, make_user):
    _, admin = await make_user("admin")
    ticket_id = await add_ticket(db)
    body = (await client.patch(f"/api/tickets/{ticket_id}", json={"priority": "urgent"}, headers=admin)).json()
    allowed = datetime.fromisoformat(body["sla_due_at"]) - datetime.fromisoformat(body["created_at"])
    assert allowed == timedelta(hours=settings.sla_hours["urgent"])
    assert body["triage"]["review"]["state"] == "pending", "a priority change is not a review"


async def test_moderator_changes_only_own_or_unassigned_tickets(db, client, make_user):
    moderator, headers = await make_user("moderator")
    colleague, _ = await make_user("moderator")
    foreign = await add_ticket(db, assigned_to=str(colleague["_id"]))
    free = await add_ticket(db)
    assert (await client.get(f"/api/tickets/{foreign}", headers=headers)).status_code == 200
    for change in ({"status": "closed"}, {"priority": "low"}):
        assert (await client.patch(f"/api/tickets/{foreign}", json=change, headers=headers)).status_code == 403
    assert (await db.tickets.find_one({"assigned_to": str(colleague["_id"])}))["status"] == "open"
    taken = await client.patch(f"/api/tickets/{free}", json={"assigned_to": str(moderator["_id"])}, headers=headers)
    assert taken.json()["assigned_to_name"] == moderator["full_name"]
    given = await client.patch(f"/api/tickets/{free}", json={"assigned_to": str(colleague["_id"])}, headers=headers)
    assert given.status_code == 200


async def test_assignee_must_be_active_staff(db, client, make_user):
    _, admin = await make_user("admin")
    customer, _ = await make_user()
    gone, _ = await make_user("moderator", is_active=False)
    path = f"/api/tickets/{await add_ticket(db, assigned_to='1' * 24)}"
    for bad in (str(customer["_id"]), str(gone["_id"]), "nobody", ""):
        assert (await client.patch(path, json={"assigned_to": bad}, headers=admin)).status_code == 422
    for field in ("status", "priority", "ticket_type"):
        assert (await client.patch(path, json={field: None}, headers=admin)).status_code == 422
    assert (await client.patch(path, json={"assigned_to": None}, headers=admin)).json()["assigned_to"] is None


async def test_assigning_someone_else_sends_them_an_email(db, client, make_user, monkeypatch):
    sent = []

    async def record(to, ticket):
        sent.append(to)

    monkeypatch.setattr(ticket_service.email_service, "send_assignment", record)
    admin, headers = await make_user("admin")
    moderator, _ = await make_user("moderator")
    path = f"/api/tickets/{await add_ticket(db)}"
    for person in (admin, moderator):
        await client.patch(path, json={"assigned_to": str(person["_id"])}, headers=headers)
    assert sent == [moderator["email"]]


async def test_no_email_is_sent_without_smtp_credentials(monkeypatch):
    monkeypatch.setattr(smtplib, "SMTP", lambda *a, **k: pytest.fail("must not connect"))
    await ticket_service.email_service.send_assignment("someone@example.com", {"title": "x"})


# --- conversation ---


async def test_first_public_staff_reply_counts_as_first_response(db, client, make_user):
    user, headers = await make_user()
    _, moderator = await make_user("moderator")
    path = f"/api/tickets/{await add_ticket(db, created_by=str(user['_id']))}"

    async def first_response():
        return (await client.get(path, headers=moderator)).json()["first_response_at"]

    await client.post(f"{path}/comments", json={"body": "more info"}, headers=headers)
    await client.post(f"{path}/comments", json={"body": "hm", "internal": True}, headers=moderator)
    assert await first_response() is None
    reply = await client.post(f"{path}/comments", json={"body": "Try again"}, headers=moderator)
    assert reply.status_code == 201
    assert (reply.json()["author_role"], reply.json()["internal"]) == ("moderator", False)
    first = await first_response()
    assert first
    await client.post(f"{path}/comments", json={"body": "Any news?"}, headers=moderator)
    assert await first_response() == first


async def test_customer_reply_reopens_a_resolved_ticket(db, client, make_user):
    user, headers = await make_user()
    _, moderator = await make_user("moderator")
    ticket_id = await add_ticket(db, created_by=str(user["_id"]), status="resolved", resolved_at=datetime.now(UTC))
    path = f"/api/tickets/{ticket_id}"
    await client.post(f"{path}/comments", json={"body": "Glad it works"}, headers=moderator)
    assert (await client.get(path, headers=headers)).json()["status"] == "resolved"
    await client.post(f"{path}/comments", json={"body": "Still broken"}, headers=headers)
    ticket = (await client.get(path, headers=moderator)).json()
    assert (ticket["status"], ticket["resolved_at"]) == ("open", None)
    assert ticket["events"][-1]["kind"] == "status_changed"


async def test_comment_rules_for_customers(db, client, make_user):
    user, headers = await make_user()
    mine = str(user["_id"])
    open_, closed = await add_ticket(db, created_by=mine), await add_ticket(db, created_by=mine, status="closed")
    note = {"body": "x", "internal": True}
    assert (await client.post(f"/api/tickets/{open_}/comments", json=note, headers=headers)).status_code == 403
    reply = {"body": "x"}
    assert (await client.post(f"/api/tickets/{closed}/comments", json=reply, headers=headers)).status_code == 409
    assert await db.comments.count_documents({}) == 0


# --- review ---


@pytest.mark.parametrize(
    ("final", "agreed"),
    [
        ({"priority": "high", "ticket_type": "bug"}, True),
        ({"priority": "high", "ticket_type": "support"}, False),
        ({"priority": "low", "ticket_type": "bug"}, False),
    ],
)
async def test_review_applies_the_human_values_and_measures_agreement(db, client, make_user, final, agreed):
    reviewer, headers = await make_user("moderator")
    expert, expert_headers = await make_user("moderator", skills=["python"])
    path = f"/api/tickets/{await add_ticket(db)}"
    response = await client.post(f"{path}/review", json=final, headers=headers)
    assert response.status_code == 200
    body = response.json()
    assert {k: body[k] for k in final} == final
    assert body["assigned_to"] == str(expert["_id"])
    review = body["triage"]["review"]
    assert (review["reason"], review["state"], review["agreed"]) == ("low_confidence", "done", agreed)
    assert review["reviewer_id"] == str(reviewer["_id"])
    allowed = datetime.fromisoformat(body["sla_due_at"]) - datetime.fromisoformat(body["created_at"])
    assert allowed == timedelta(hours=settings.sla_hours[final["priority"]])
    assert [e["kind"] for e in body["events"]] == ["reviewed", "assigned"]
    assert (await client.post(f"{path}/review", json=final, headers=expert_headers)).status_code == 409


async def test_correcting_an_unsampled_ticket_is_voluntary(db, client, make_user):
    owner, headers = await make_user("moderator")
    ticket_id = await add_ticket(db, assigned_to=str(owner["_id"]), triage=triage_doc(reason=None, decision="auto"))
    body = (
        await client.post(
            f"/api/tickets/{ticket_id}/review", json={"priority": "low", "ticket_type": "bug"}, headers=headers
        )
    ).json()
    assert body["triage"]["review"]["reason"] == "voluntary"
    assert body["triage"]["review"]["agreed"] is False
    assert body["assigned_to"] == str(owner["_id"]), "a review does not take the ticket away"


async def test_moderator_cannot_review_a_colleagues_ticket(db, client, make_user):
    _, headers = await make_user("moderator")
    path = f"/api/tickets/{await add_ticket(db, assigned_to='1' * 24)}/review"
    final = {"priority": "low", "ticket_type": "bug"}
    assert (await client.post(path, json=final, headers=headers)).status_code == 403
    _, admin = await make_user("admin")
    assert (await client.post(path, json=final, headers=admin)).status_code == 200


async def test_active_filter_lists_open_and_in_progress_only(db, client, make_user):
    _, headers = await make_user("admin")
    for status in ("open", "in_progress", "resolved", "closed"):
        await add_ticket(db, status=status)
    page = (await client.get("/api/tickets?status=active", headers=headers)).json()
    assert sorted(t["status"] for t in page["items"]) == ["in_progress", "open"]
    assert page["total"] == 2


async def test_review_before_triage_finished_ends_the_job(db, client, make_user):
    _, headers = await make_user("admin")
    ticket_id = await add_ticket(db, triage=new_triage(datetime.now(UTC)))
    final = {"priority": "low", "ticket_type": "other"}
    body = (await client.post(f"/api/tickets/{ticket_id}/review", json=final, headers=headers)).json()
    assert body["triage"]["state"] == "done"
    assert body["triage"]["review"]["agreed"] is None


async def test_only_one_of_two_simultaneous_reviews_counts(db, client, make_user, monkeypatch):
    _, headers = await make_user("admin")
    ticket_id = await add_ticket(db)
    both_have_read = asyncio.Barrier(2)

    async def nobody(db, skills):
        await both_have_read.wait()

    monkeypatch.setattr(ticket_service, "find_assignee", nobody)
    finals = [{"priority": p, "ticket_type": "bug"} for p in ("low", "high")]
    responses = await asyncio.gather(
        *(client.post(f"/api/tickets/{ticket_id}/review", json=f, headers=headers) for f in finals)
    )
    assert sorted(r.status_code for r in responses) == [200, 409]
    assert await db.events.count_documents({"ticket_id": ticket_id, "kind": "reviewed"}) == 1


async def test_review_is_refused_when_triage_finished_meanwhile(db, client, make_user, monkeypatch):
    """The reviewer saw no suggestion, so recording `agreed` against the new one would be made-up evidence."""
    _, headers = await make_user("admin")
    ticket_id = await add_ticket(db, triage=new_triage(datetime.now(UTC)))

    async def triage_finishes(db, skills):
        await db.tickets.update_many({}, {"$set": {"triage": triage_doc()}})

    monkeypatch.setattr(ticket_service, "find_assignee", triage_finishes)
    final = {"priority": "low", "ticket_type": "bug"}
    response = await client.post(f"/api/tickets/{ticket_id}/review", json=final, headers=headers)
    assert response.status_code == 409
    assert (await db.tickets.find_one({}))["triage"]["review"]["state"] == "pending"


# --- answer ---


async def add_reply(db, ticket_id, body, internal=False, role="moderator"):
    await db.comments.insert_one(
        {
            "ticket_id": ticket_id,
            "author_id": "2" * 24,
            "author_name": "Someone",
            "author_role": role,
            "body": body,
            "internal": internal,
            "created_at": datetime.now(UTC),
        }
    )


async def test_similar_finds_solved_tickets_only(db, client, make_user):
    _, headers = await make_user("moderator")
    vpn = {"title": "VPN disconnects", "description": "The VPN connection drops every ten minutes on my laptop."}
    solved = await add_ticket(db, **vpn, status="resolved")
    await add_reply(db, solved, "Old answer")
    await add_reply(db, solved, "Update the VPN client.")
    await add_reply(db, solved, "user is annoying", internal=True)
    await add_reply(db, solved, "Thanks!", role="user")
    await add_ticket(db, **vpn)  # still open
    await add_ticket(
        db,
        title="Invoice copy",
        description="Please send the invoice for my laptop order from March, accounting needs it for the report.",
        status="closed",
    )
    asked = await add_ticket(db, title='-VPN "drops"', description="VPN connection drops on laptop -now")
    response = await client.get(f"/api/tickets/{asked}/similar", headers=headers)
    assert response.status_code == 200, response.text
    [match] = response.json()
    assert (match["id"], match["resolution"], match["status"]) == (solved, "Update the VPN client.", "resolved")
    assert 0.2 < match["score"] <= 1


async def test_draft_reply_uses_public_messages_only(db, client, make_user, monkeypatch):
    _, headers = await make_user("moderator")
    vpn = {"title": "VPN disconnects", "description": "The VPN connection drops."}
    solved = await add_ticket(db, **vpn, status="closed")
    await add_reply(db, solved, "Update the VPN client.")
    await add_ticket(db, **vpn, status="closed")  # no answer to learn from
    asked = await add_ticket(db, **vpn)
    await add_reply(db, asked, "Hello?", role="user")
    await add_reply(db, asked, "internal remark", internal=True)
    await add_reply(db, asked, "Which version?")
    seen = {}

    async def draft(title, description, conversation, similar):
        seen.update(conversation=conversation, similar=similar)
        return "Hi [#1]", "model-a"

    monkeypatch.setattr(ai_service, "draft_reply", draft)
    response = await client.post(f"/api/tickets/{asked}/draft-reply", headers=headers)
    assert response.json() == {
        "draft": "Hi [#1]",
        "model": "model-a",
        "sources": [{"id": solved, "number": 1, "title": "VPN disconnects"}],
    }
    assert seen["conversation"] == ["Customer: Hello?", "Support: Which version?"]
    assert seen["similar"] == [{"number": 1, "title": "VPN disconnects", "resolution": "Update the VPN client."}]


async def test_staff_list_shows_active_staff_and_load(db, client, make_user):
    moderator, headers = await make_user("moderator", skills=["python"])
    await make_user("admin", is_active=False)
    await make_user()
    await add_ticket(db, assigned_to=str(moderator["_id"]))
    await add_ticket(db, assigned_to=str(moderator["_id"]), status="closed")
    assert (await client.get("/api/staff", headers=headers)).json() == [
        {
            "id": str(moderator["_id"]),
            "name": moderator["full_name"],
            "role": "moderator",
            "skills": ["python"],
            "open_tickets": 1,
        }
    ]
