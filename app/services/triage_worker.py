"""The triage queue. A ticket document is its own job: no broker, and a crash cannot lose work.

Delivery is at least once. A claim is a lease, and every later write is fenced on (state running, attempts as claimed),
so a worker that lost its lease, or whose ticket a human already handled, writes nothing.
"""

import asyncio
import logging
import random
from datetime import timedelta

from pymongo import ReturnDocument

from app.config import settings
from app.services import email_service
from app.services.ai_service import TriageOutcome, ai_service
from app.services.stats_service import model_calibration
from app.services.ticket_service import add_events, display_name, find_assignee, sla_due, utcnow

logger = logging.getLogger(__name__)

POLL_SECONDS = 2
_wake: asyncio.Event | None = None


def wake() -> None:
    """Tell the worker in this process that there is a new job. Other processes find it by polling."""
    if _wake:
        _wake.set()


async def claim(db) -> dict | None:
    """Take the oldest due job: a queued one, or a running one whose worker let the lease run out."""
    now = utcnow()
    return await db.tickets.find_one_and_update(
        {
            "$or": [
                {"triage.state": "queued", "triage.run_at": {"$lte": now}},
                {"triage.state": "running", "triage.lease_until": {"$lt": now}},
            ]
        },
        {
            "$set": {
                "triage.state": "running",
                "triage.lease_until": now + timedelta(seconds=settings.triage_lease_seconds),
            },
            "$inc": {"triage.attempts": 1},
        },
        sort=[("triage.run_at", 1)],
        return_document=ReturnDocument.AFTER,
    )


async def _write(db, ticket: dict, changes: dict) -> dict | None:
    """The fence. None means this worker no longer owns the job and nothing was written."""
    return await db.tickets.find_one_and_update(
        {"_id": ticket["_id"], "triage.state": "running", "triage.attempts": ticket["triage"]["attempts"]},
        {"$set": {"triage.lease_until": None, **changes}},
        return_document=ReturnDocument.AFTER,
    )


def pending_review(reason: str) -> dict:
    return {"reason": reason, "state": "pending", "agreed": None, "reviewer_id": None, "reviewed_at": None}


def decide(confidence: float, suspicious: bool, threshold: float | None, rng=random) -> tuple[str, dict | None]:
    """(decision, review). The threshold is learned from reviews; None = the model has not earned automation yet."""
    if suspicious:
        return "review", pending_review("suspicious")
    if threshold is None or confidence < threshold:
        return "review", pending_review("low_confidence")
    # Without this sample, agreement above the threshold would only be measured on tickets somebody complained about.
    return "auto", pending_review("audit") if rng.random() < settings.audit_rate else None


async def process_next(db) -> bool:
    """Claim and handle one job. False when nothing is due."""
    ticket = await claim(db)
    if ticket is None:
        return False
    attempts = ticket["triage"]["attempts"]
    if attempts > settings.triage_max_attempts:
        await _fail(db, ticket, "The worker stopped during every attempt")
        return True
    last = attempts == settings.triage_max_attempts
    try:
        outcome = await ai_service.triage(ticket["title"], ticket["description"], allow_fallback=last)
    except Exception as exc:
        logger.warning("Triage attempt %d of ticket %s failed: %s", attempts, ticket["_id"], type(exc).__name__)
        error = f"{type(exc).__name__}: {exc}"[:200]
        if last:
            await _fail(db, ticket, error)
        else:
            retry_at = utcnow() + timedelta(seconds=15 * 2**attempts)
            await _write(db, ticket, {"triage.state": "queued", "triage.run_at": retry_at, "triage.error": error})
        return True
    await _finish(db, ticket, outcome)
    return True


async def _fail(db, ticket: dict, error: str) -> None:
    changes = {"triage.state": "failed", "triage.error": error, "triage.review": pending_review("failed")}
    if await _write(db, ticket, changes):
        await add_events(db, ticket, None, [("triaged", {"decision": "failed"})])


async def _finish(db, ticket: dict, outcome: TriageOutcome) -> None:
    suggestion = outcome.suggestion.model_dump(mode="json")
    confidence = suggestion.pop("confidence")
    threshold = (await model_calibration(db, outcome.model))["threshold"]
    decision, review = decide(confidence, outcome.suspicious, threshold)

    changes = {
        "ai_notes": suggestion["notes"],
        "updated_at": utcnow(),
        "triage.state": "done",
        "triage.error": None,
        "triage.model": outcome.model,
        "triage.latency_ms": outcome.latency_ms,
        "triage.confidence": confidence,
        "triage.suggestion": suggestion,
        "triage.decision": decision,
        "triage.review": review,
    }
    assignee = None
    if decision == "auto":
        changes |= {k: suggestion[k] for k in ("priority", "ticket_type", "required_skills")}
        changes["sla_due_at"] = sla_due(ticket["created_at"], suggestion["priority"])
        if not ticket.get("assigned_to"):  # a re-run keeps the person who already has the ticket
            assignee = await find_assignee(db, suggestion["required_skills"])
            if assignee:
                changes["assigned_to"] = str(assignee["_id"])

    updated = await _write(db, ticket, changes)
    if updated is None:
        logger.info("Dropped a late triage result for ticket %s", ticket["_id"])
        return
    facts = {"decision": decision, "model": outcome.model, "confidence": confidence}
    events = [("triaged", {**facts, "priority": suggestion["priority"], "ticket_type": suggestion["ticket_type"]})]
    if assignee:
        events.append(("assigned", {"to": display_name(assignee)}))
    await add_events(db, ticket, None, events)
    if assignee:
        await email_service.send_assignment(assignee["email"], updated)


async def run_forever(db, stop: asyncio.Event) -> None:
    global _wake
    _wake = asyncio.Event()
    while not stop.is_set():
        _wake.clear()  # before looking, so a ticket created during process_next is not missed
        try:
            if await process_next(db):
                continue
        except Exception:
            logger.exception("Triage worker error; the lease expires and the job is retried")
        try:
            await asyncio.wait_for(_wake.wait(), POLL_SECONDS)
        except TimeoutError:
            pass
