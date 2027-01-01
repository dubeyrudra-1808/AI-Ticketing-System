"""The triage queue against a real MongoDB: claims, leases, fencing, retries and the decision to act or ask."""

import asyncio
import random
import smtplib
from collections import Counter
from datetime import UTC, datetime, timedelta

import pytest

from app.config import settings
from app.models.ticket import new_triage
from app.services import email_service, triage_worker
from app.services.ai_service import AIUnavailable, Suggestion, TriageOutcome, ai_service
from app.services.stats_service import model_calibration
from app.services.ticket_service import pick_assignee
from app.services.triage_worker import claim, decide, process_next

MODEL = "model-a"


def outcome(priority="high", ticket_type="bug", skills=("python",), confidence=0.95, model=MODEL, suspicious=False):
    suggestion = Suggestion(
        priority=priority,
        ticket_type=ticket_type,
        required_skills=list(skills),
        notes="Check the logs",
        confidence=confidence,
    )
    return TriageOutcome(suggestion=suggestion, model=model, latency_ms=12, suspicious=suspicious)


@pytest.fixture
def ai(monkeypatch):
    """Answer every triage call with `respond(allow_fallback)`. Returns a setter."""

    def use(respond):
        async def triage(title, description, *, allow_fallback=False):
            result = respond(allow_fallback)
            return await result if asyncio.iscoroutine(result) else result

        monkeypatch.setattr(ai_service, "triage", triage)

    use(lambda allow_fallback: outcome())
    return use


def ticket_doc(**fields):
    now = datetime.now(UTC)
    return {
        "title": "Export fails",
        "description": "The export button does nothing.",
        "status": "open",
        "priority": "medium",
        "ticket_type": None,
        "required_skills": [],
        "created_by": "0" * 24,
        "assigned_to": None,
        "created_at": now,
        "triage": new_triage(now),
        **fields,
    }


async def queue_ticket(db, **fields):
    return (await db.tickets.insert_one(ticket_doc(**fields))).inserted_id


async def add_evidence(db, agreed=20, disagreed=0, confidence=0.95, reason="low_confidence", model=MODEL):
    """Finished reviews the threshold is learned from."""
    now = datetime.now(UTC)
    await db.tickets.insert_many(
        ticket_doc(
            status="closed",
            triage=new_triage(now)
            | {
                "state": "done",
                "model": model,
                "confidence": confidence,
                "review": {"reason": reason, "state": "done", "agreed": i < agreed, "reviewed_at": now},
            },
        )
        for i in range(agreed + disagreed)
    )


async def expire_lease(db, ticket_id):
    await db.tickets.update_one(
        {"_id": ticket_id}, {"$set": {"triage.lease_until": datetime.now(UTC) - timedelta(seconds=1)}}
    )


async def make_due(db, ticket_id):
    await db.tickets.update_one({"_id": ticket_id}, {"$set": {"triage.run_at": datetime.now(UTC)}})


# --- queue ---


async def test_concurrent_claims_never_share_a_ticket(db):
    await db.tickets.insert_many([ticket_doc() for _ in range(50)])

    async def worker():
        mine = []
        while ticket := await claim(db):
            mine.append(ticket["_id"])
        return mine

    claimed = [i for ids in await asyncio.gather(*(worker() for _ in range(20))) for i in ids]
    assert len(claimed) == 50
    assert len(set(claimed)) == 50
    assert await db.tickets.count_documents({"triage.attempts": 1, "triage.state": "running"}) == 50


async def test_oldest_due_job_goes_first_and_future_jobs_wait(db):
    now = datetime.now(UTC)
    newer = await queue_ticket(db, triage=new_triage(now - timedelta(minutes=1)))
    older = await queue_ticket(db, triage=new_triage(now - timedelta(minutes=5)))
    await queue_ticket(db, triage=new_triage(now + timedelta(minutes=5)))
    assert [(await claim(db))["_id"], (await claim(db))["_id"], await claim(db)] == [older, newer, None]


async def test_crashed_workers_ticket_is_picked_up_after_its_lease(db, ai):
    ticket_id = await queue_ticket(db)
    assert await claim(db)  # this worker dies here
    assert await process_next(db) is False, "the lease still protects the job"

    await expire_lease(db, ticket_id)
    assert await process_next(db) is True
    triage = (await db.tickets.find_one({"_id": ticket_id}))["triage"]
    assert (triage["state"], triage["attempts"], triage["lease_until"]) == ("done", 2, None)


async def test_late_worker_cannot_overwrite_the_result_of_its_successor(db, ai):
    ticket_id = await queue_ticket(db)
    started, release = asyncio.Event(), asyncio.Event()

    async def hang():
        started.set()
        await release.wait()
        return outcome(priority="low", confidence=0.1)

    ai(lambda _: hang())
    late = asyncio.create_task(process_next(db))
    await started.wait()

    await expire_lease(db, ticket_id)
    ai(lambda _: outcome(priority="urgent"))
    await process_next(db)
    release.set()
    await late

    ticket = await db.tickets.find_one({"_id": ticket_id})
    assert ticket["triage"]["suggestion"]["priority"] == "urgent"
    assert await db.events.count_documents({"ticket_id": str(ticket_id), "kind": "triaged"}) == 1


async def test_late_worker_cannot_write_while_its_successor_is_still_running(db, ai):
    ticket_id = await queue_ticket(db)
    started, release = asyncio.Event(), asyncio.Event()

    async def hang():
        started.set()
        await release.wait()
        return outcome()

    ai(lambda _: hang())
    late = asyncio.create_task(process_next(db))
    await started.wait()
    await expire_lease(db, ticket_id)
    successor = await claim(db)
    release.set()
    await late
    assert (await db.tickets.find_one({"_id": ticket_id})) == successor


async def test_late_failure_cannot_requeue_a_finished_ticket(db, ai):
    ticket_id = await queue_ticket(db)
    started, release = asyncio.Event(), asyncio.Event()

    async def hang_then_fail():
        started.set()
        await release.wait()
        raise AIUnavailable("timeout")

    ai(lambda _: hang_then_fail())
    late = asyncio.create_task(process_next(db))
    await started.wait()
    await expire_lease(db, ticket_id)
    ai(lambda _: outcome())
    await process_next(db)
    release.set()
    await late
    assert (await db.tickets.find_one({"_id": ticket_id}))["triage"]["state"] == "done"


@pytest.mark.parametrize("change", [{"priority": "low"}, {"ticket_type": "feature"}, {"status": "resolved"}])
async def test_human_change_during_triage_wins(db, ai, client, make_user, change):
    await add_evidence(db)  # without this the worker would not touch the ticket anyway
    _, admin = await make_user("admin")
    ticket_id = await queue_ticket(db)
    started, release = asyncio.Event(), asyncio.Event()

    async def slow():
        started.set()
        await release.wait()
        return outcome(priority="urgent")

    ai(lambda _: slow())
    worker = asyncio.create_task(process_next(db))
    await started.wait()
    response = await client.patch(f"/api/tickets/{ticket_id}", json=change, headers=admin)
    assert response.status_code == 200
    release.set()
    await worker

    ticket = await db.tickets.find_one({"_id": ticket_id})
    expected = {"priority": "medium", "ticket_type": None, "status": "open"} | change
    assert {k: ticket[k] for k in expected} == expected
    assert ticket["assigned_to"] is None
    assert (ticket["triage"]["state"], ticket["triage"]["suggestion"]) == ("done", None)
    assert await process_next(db) is False


async def test_human_change_removes_a_waiting_job(db, ai, client, make_user):
    _, admin = await make_user("admin")
    ticket_id = await queue_ticket(db)
    # Same value as before: confirming "medium" is a decision too.
    await client.patch(f"/api/tickets/{ticket_id}", json={"priority": "medium"}, headers=admin)
    assert await process_next(db) is False


async def test_retries_back_off_then_fall_back_to_the_local_model(db, ai):
    ticket_id = await queue_ticket(db)

    def flaky(allow_fallback):
        if allow_fallback:
            return outcome(model="local-nb-v1")
        raise AIUnavailable("quota")

    ai(flaky)
    waits = []
    for attempt in (1, 2):
        assert await process_next(db) is True
        triage = (await db.tickets.find_one({"_id": ticket_id}))["triage"]
        assert (triage["state"], triage["attempts"], triage["error"]) == ("queued", attempt, "AIUnavailable: quota")
        waits.append(triage["run_at"] - datetime.now(UTC))
        assert await process_next(db) is False, "must wait for the backoff"
        await make_due(db, ticket_id)
    assert timedelta(seconds=10) < waits[0] < waits[1]

    await process_next(db)
    triage = (await db.tickets.find_one({"_id": ticket_id}))["triage"]
    assert (triage["state"], triage["model"], triage["error"]) == ("done", "local-nb-v1", None)


async def test_crash_loop_ends_with_a_human(db, ai):
    ticket_id = await queue_ticket(db)
    for _ in range(settings.triage_max_attempts):
        assert await claim(db)
        await expire_lease(db, ticket_id)
    await process_next(db)
    triage = (await db.tickets.find_one({"_id": ticket_id}))["triage"]
    assert triage["state"] == "failed"
    assert (triage["review"]["reason"], triage["review"]["state"]) == ("failed", "pending")
    assert await process_next(db) is False


async def test_failure_of_the_last_attempt_ends_with_a_human(db, ai):
    ticket_id = await queue_ticket(db)

    def broken(allow_fallback):
        raise ValueError("bug in the fallback")

    ai(broken)
    for _ in range(settings.triage_max_attempts):
        assert await process_next(db) is True
        await make_due(db, ticket_id)
    triage = (await db.tickets.find_one({"_id": ticket_id}))["triage"]
    assert (triage["state"], triage["review"]["reason"]) == ("failed", "failed")


async def test_wake_starts_the_worker_at_once_and_errors_do_not_stop_it(db, ai, monkeypatch):
    monkeypatch.setattr(triage_worker, "POLL_SECONDS", 30)
    real, calls = process_next, []

    async def flaky(db):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database hiccup")
        return await real(db)

    monkeypatch.setattr(triage_worker, "process_next", flaky)
    stop = asyncio.Event()
    worker = asyncio.create_task(triage_worker.run_forever(db, stop))
    while not calls:
        await asyncio.sleep(0.01)
    ticket_id = await queue_ticket(db)
    async with asyncio.timeout(5):
        triage_worker.wake()
        while (await db.tickets.find_one({"_id": ticket_id}))["triage"]["state"] != "done":
            await asyncio.sleep(0.01)
        stop.set()
        triage_worker.wake()
        await worker


# --- decision ---


async def test_without_evidence_everything_goes_to_review(db, ai, make_user):
    await make_user("moderator", skills=["python"])
    ticket_id = await queue_ticket(db)
    ai(lambda _: outcome(confidence=1.0))
    await process_next(db)
    ticket = await db.tickets.find_one({"_id": ticket_id})
    assert (ticket["priority"], ticket["ticket_type"], ticket["required_skills"]) == ("medium", None, [])
    assert ticket["assigned_to"] is None
    assert ticket["ai_notes"] == "Check the logs"
    triage = ticket["triage"]
    assert (triage["decision"], triage["review"]["reason"], triage["review"]["state"]) == (
        "review",
        "low_confidence",
        "pending",
    )
    assert triage["suggestion"] == {
        "priority": "high",
        "ticket_type": "bug",
        "required_skills": ["python"],
        "notes": "Check the logs",
    }


async def test_above_the_learned_threshold_the_ticket_is_routed(db, ai, make_user, monkeypatch):
    monkeypatch.setattr(random, "random", lambda: 0.99)
    await add_evidence(db, agreed=20)
    moderator, _ = await make_user("moderator", skills=["Python"])
    ticket_id = await queue_ticket(db)
    await process_next(db)
    ticket = await db.tickets.find_one({"_id": ticket_id})
    assert (ticket["priority"], ticket["ticket_type"], ticket["required_skills"]) == ("high", "bug", ["python"])
    assert ticket["assigned_to"] == str(moderator["_id"])
    assert ticket["sla_due_at"] - ticket["created_at"] == timedelta(hours=settings.sla_hours["high"])
    assert (ticket["triage"]["decision"], ticket["triage"]["review"]) == ("auto", None)
    events = await db.events.find({"ticket_id": str(ticket_id)}).to_list()
    assert {(e["kind"], e["actor_name"], e["actor_id"]) for e in events} == {
        ("triaged", "AI triage", None),
        ("assigned", "AI triage", None),
    }


@pytest.mark.parametrize(
    ("evidence", "result"),
    [
        ({"agreed": 20}, {"confidence": 0.85}),  # only the top band earned trust
        ({"agreed": 14}, {}),  # too few reviews
        ({"agreed": 20, "disagreed": 5}, {}),  # not often enough right
        ({"agreed": 40, "model": "model-b"}, {}),  # another model's record does not count
        ({"agreed": 40, "reason": "voluntary"}, {}),  # biased sample
        ({"agreed": 40, "reason": "suspicious"}, {}),
    ],
)
async def test_evidence_that_does_not_earn_automation(db, ai, evidence, result):
    await add_evidence(db, **evidence)
    ticket_id = await queue_ticket(db)
    ai(lambda _: outcome(**result))
    await process_next(db)
    ticket = await db.tickets.find_one({"_id": ticket_id})
    assert (ticket["triage"]["decision"], ticket["priority"]) == ("review", "medium")


async def test_voluntary_reviews_do_not_enter_calibration(db):
    await add_evidence(db, agreed=3, disagreed=1)
    await add_evidence(db, agreed=2, reason="audit")
    await add_evidence(db, agreed=0, disagreed=9, reason="voluntary")
    report = await model_calibration(db, MODEL)
    assert (report["reviewed"], report["agreement"]) == (6, pytest.approx(5 / 6))


async def test_suspicious_text_is_never_routed_automatically(db, ai):
    await add_evidence(db, agreed=50)
    ticket_id = await queue_ticket(db)
    ai(lambda _: outcome(confidence=1.0, suspicious=True))
    await process_next(db)
    ticket = await db.tickets.find_one({"_id": ticket_id})
    assert (ticket["triage"]["decision"], ticket["triage"]["review"]["reason"]) == ("review", "suspicious")
    assert ticket["priority"] == "medium"


async def test_audited_ticket_is_routed_and_reviewed(db, ai, monkeypatch):
    monkeypatch.setattr(random, "random", lambda: 0.0)
    await add_evidence(db)
    ticket_id = await queue_ticket(db)
    await process_next(db)
    ticket = await db.tickets.find_one({"_id": ticket_id})
    assert ticket["priority"] == "high"
    assert ticket["triage"]["decision"] == "auto"
    assert (ticket["triage"]["review"]["reason"], ticket["triage"]["review"]["state"]) == ("audit", "pending")


def test_audit_takes_the_configured_share():
    rng = random.Random(1)
    reviews = Counter(bool(decide(0.95, False, 0.9, rng)[1]) for _ in range(5000))
    assert reviews[True] / 5000 == pytest.approx(settings.audit_rate, abs=0.015)


# --- assignment ---


def person(name, role="moderator", skills=()):
    return {"_id": name, "role": role, "skills": list(skills)}


async def test_skill_with_regex_characters_does_not_break_assignment(db, ai, make_user):
    await add_evidence(db)
    await make_user("moderator", skills=["java"])
    expert, _ = await make_user("moderator", skills=["C++ / embedded"])
    ticket_id = await queue_ticket(db)
    ai(lambda _: outcome(skills=["c++", "(unclosed", "*"]))
    await process_next(db)
    assert (await db.tickets.find_one({"_id": ticket_id}))["assigned_to"] == str(expert["_id"])


async def test_least_loaded_moderator_wins_a_tie(db, ai, make_user):
    await add_evidence(db)
    busy, _ = await make_user("moderator", skills=["python"])
    free, _ = await make_user("moderator", skills=["python"])
    await make_user("moderator", skills=["python"], is_active=False)
    await queue_ticket(db, assigned_to=str(busy["_id"]), triage=None)
    # A closed ticket is not load.
    await queue_ticket(db, assigned_to=str(free["_id"]), triage=None, status="closed")
    await queue_ticket(db, assigned_to=str(free["_id"]), triage=None, status="resolved")
    ticket_id = await queue_ticket(db)
    await process_next(db)
    assert (await db.tickets.find_one({"_id": ticket_id}))["assigned_to"] == str(free["_id"])


def test_more_matching_skills_beat_a_lower_load():
    staff = [person("one", skills=["python"]), person("two", skills=["Python", "billing"])]
    assert pick_assignee(staff, {"two": 9}, ["python", "billing"])["_id"] == "two"


def test_no_skill_match_goes_to_the_least_loaded_admin():
    staff = [person("mod", skills=["python"]), person("a1", "admin"), person("a2", "admin")]
    assert pick_assignee(staff, {"a1": 3, "a2": 1}, ["cobol"])["_id"] == "a2"
    assert pick_assignee(staff[:1], {}, ["cobol"]) is None


# --- email ---


@pytest.fixture
def outbox(monkeypatch):
    sent = []

    class FakeSMTP:
        def __init__(self, host, port, timeout):
            assert timeout

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            pass

        def starttls(self, context):
            pass

        def login(self, user, password):
            pass

        def send_message(self, message):
            sent.append(message)

    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(settings, "smtp_user", "user")
    monkeypatch.setattr(settings, "smtp_password", "password")
    return sent


async def test_ticket_html_is_escaped_in_the_assignment_email(db, ai, make_user, outbox):
    await add_evidence(db)
    moderator, _ = await make_user("moderator", skills=["python"])
    await queue_ticket(
        db,
        title="<b>Hi</b>\r\nBcc: victim@example.com",
        description="<script>alert(1)</script>",
    )
    await process_next(db)
    [message] = outbox
    html = message.get_content()
    assert "<script>" not in html and "&lt;script&gt;alert(1)&lt;/script&gt;" in html
    assert "<b>" not in html
    assert message["Subject"] == "Ticket assigned: <b>Hi</b> Bcc: victim@example.com"
    assert message["Bcc"] is None
    assert message["To"] == moderator["email"]


async def test_email_failure_does_not_fail_triage_or_log_the_recipient(db, ai, make_user, outbox, monkeypatch, caplog):
    def refuse(message):
        raise smtplib.SMTPRecipientsRefused({message["To"]: (550, b"no such user")})

    monkeypatch.setattr(email_service, "_send", refuse)
    await add_evidence(db)
    moderator, _ = await make_user("moderator", skills=["python"])
    ticket_id = await queue_ticket(db)
    await process_next(db)
    assert (await db.tickets.find_one({"_id": ticket_id}))["triage"]["state"] == "done"
    assert "SMTPRecipientsRefused" in caplog.text
    assert moderator["email"] not in caplog.text
