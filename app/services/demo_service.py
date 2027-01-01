"""Fill an empty database with two weeks of invented tickets.

Nothing here makes up how good the AI is: the real local classifier answers each ticket, the ticket's own label plays
the human reviewer, and the same decide() as in production turns the resulting agreement into routing.
"""

import json
import random
import secrets
import time
from datetime import datetime, timedelta
from pathlib import Path

from bson import ObjectId

from app.config import settings
from app.models.ticket import new_triage
from app.models.user import UserInDB
from app.services import local_model
from app.services.calibration import calibrate
from app.services.redaction import looks_like_injection
from app.services.ticket_service import event_doc, pick_assignee, reserve_numbers, sla_due, utcnow
from app.services.triage_worker import decide
from app.utils.security import get_password_hash

DATA_FILE = Path(__file__).parent.parent / "data" / "demo_tickets.jsonl"
DAYS = 13
LEFT_TO_REVIEW = 15
PEOPLE = [
    ("customer", "Demo Customer", "user", []),
    ("agent", "Demo Agent", "moderator", ["account", "billing", "data-export"]),
    ("admin", "Demo Admin", "admin", []),
    ("backend", "Demo Backend Engineer", "moderator", ["api", "integrations", "database", "python", "c++"]),
    ("frontend", "Demo Frontend Engineer", "moderator", ["ui", "mobile", "javascript", "react"]),
    ("infra", "Demo Infrastructure Engineer", "moderator", ["devops", "networking", "performance", "security", "sso"]),
]


def read_rows() -> list[dict]:
    with DATA_FILE.open(encoding="utf-8") as lines:
        return [json.loads(line) for line in lines if line.strip()]


def _people(start: datetime) -> list[dict]:
    unusable = get_password_hash(secrets.token_urlsafe(32))
    return [
        {
            "_id": ObjectId(),
            "email": f"{name}@demo.example.com",
            "username": f"demo-{name}",
            "hashed_password": unusable,
            "full_name": full_name,
            "role": role,
            "skills": skills,
            "is_active": True,
            "created_at": start,
            "updated_at": None,
            "demo": True,
        }
        for name, full_name, role, skills in PEOPLE
    ]


async def seed_demo(db, reset: bool = False) -> None:
    # Demo login needs no password, and demo staff would be assigned real tickets.
    if await db.users.find_one({"demo": {"$ne": True}}):
        raise RuntimeError("This database has real users. Use an empty database for the demo.")
    if not reset and await db.users.find_one({"demo": True}):
        return
    # Also without reset: demo tickets without demo users are the remains of a seed that was interrupted.
    for name in ("users", "tickets", "comments", "events"):
        await db[name].delete_many({"demo": True})

    rng = random.Random(7)
    now = utcnow()
    rows = read_rows()
    rng.shuffle(rows)
    # The newest tickets wait for the visitor to review them, and a few of those are already late.
    spans = [(30, DAYS * 24)] * (len(rows) - LEFT_TO_REVIEW) + [(0.2, 30)] * LEFT_TO_REVIEW
    hours_ago = sorted((rng.uniform(*span) for span in spans), reverse=True)

    people = _people(now - timedelta(days=DAYS + 1))
    customer, agent = UserInDB(**people[0]), UserInDB(**people[1])
    by_id = {p["_id"]: UserInDB(**p) for p in people}
    first_number = await reserve_numbers(db, len(rows))
    tickets, comments, events = [], [], []
    reviews: list[tuple[float, bool]] = []
    load: dict[str, int] = {}

    for i, (row, age) in enumerate(zip(rows, hours_ago, strict=True)):
        created = now - timedelta(hours=age)
        started = time.perf_counter()
        suggestion = local_model.predict(row["title"], row["description"]).model_dump(mode="json")
        latency_ms = round((time.perf_counter() - started) * 1000)
        confidence = suggestion.pop("confidence")
        suspicious = looks_like_injection(f"{row['title']}\n{row['description']}")
        threshold = calibrate(reviews, target=settings.auto_target, min_samples=settings.min_band_samples)["threshold"]
        decision, review = decide(confidence, suspicious, threshold, rng)

        ticket = {
            "_id": ObjectId(),
            "number": first_number + i,
            "title": row["title"],
            "description": row["description"],
            "status": "open",
            "priority": "medium",
            "ticket_type": None,
            "required_skills": [],
            "ai_notes": suggestion["notes"],
            "created_by": str(customer.id),
            "assigned_to": None,
            "created_at": created,
            "updated_at": created,
            "first_response_at": None,
            "resolved_at": None,
            "triage": new_triage(created)
            | {
                "state": "done",
                "attempts": 1,
                "model": local_model.MODEL_NAME,
                "latency_ms": latency_ms,
                "confidence": confidence,
                "suggestion": suggestion,
                "decision": decision,
                "review": review,
            },
            "demo": True,
        }
        tickets.append(ticket)

        def log(at, actor, kind, data, ticket=ticket):
            events.append(event_doc(ticket, actor, kind, data, at))

        def reply(at, author, body, ticket=ticket):
            comments.append(
                {
                    "ticket_id": str(ticket["_id"]),
                    "author_id": str(author.id),
                    "author_name": author.full_name,
                    "author_role": author.role.value,
                    "body": body,
                    "internal": False,
                    "created_at": at,
                    "demo": True,
                }
            )

        log(created, customer, "created", {})
        facts = {k: suggestion[k] for k in ("priority", "ticket_type")}
        ai = {"decision": decision, "model": local_model.MODEL_NAME, "confidence": confidence}
        log(created, None, "triaged", ai | facts)

        routed_at = created
        if decision == "auto":
            ticket.update(facts, required_skills=suggestion["required_skills"])
        if review and i < len(rows) - LEFT_TO_REVIEW:
            routed_at = created + timedelta(minutes=rng.uniform(5, 90))
            label = {k: row[k] for k in facts}
            agreed = label == facts
            review.update(state="done", agreed=agreed, reviewer_id=str(agent.id), reviewed_at=routed_at)
            if review["reason"] != "suspicious":
                reviews.append((confidence, agreed))
            ticket.update(label, required_skills=suggestion["required_skills"])
            log(routed_at, agent, "reviewed", {**label, "reason": review["reason"], "agreed": agreed})
        ticket["sla_due_at"] = sla_due(created, ticket["priority"])
        if ticket["ticket_type"] is None:
            continue

        assignee = by_id[pick_assignee(people, load, ticket["required_skills"])["_id"]]
        ticket["assigned_to"] = str(assignee.id)
        log(routed_at, agent if review and decision == "review" else None, "assigned", {"to": assignee.full_name})

        solved_at = routed_at + (ticket["sla_due_at"] - created) * rng.uniform(0.1, 1.15)
        solved = solved_at < now and rng.random() < 0.95
        if solved or rng.random() < 0.5:
            replied_at = routed_at + (min(solved_at, now) - routed_at) * rng.uniform(0.05, 0.4)
            reply(replied_at, assignee, "Thank you for the details. I am looking into it and will answer here.")
            log(replied_at, assignee, "status_changed", {"from": "open", "to": "in_progress"})
            ticket.update(status="in_progress", first_response_at=replied_at, updated_at=replied_at)
        if solved:
            reply(solved_at, assignee, row["resolution"])
            status = rng.choice(["resolved", "closed"])
            log(solved_at, assignee, "status_changed", {"from": "in_progress", "to": status})
            ticket.update(status=status, resolved_at=solved_at, updated_at=solved_at)
        else:
            load[str(assignee.id)] = load.get(str(assignee.id), 0) + 1

    await db.tickets.insert_many(tickets)
    await db.comments.insert_many(comments)
    await db.events.insert_many(events)
    await db.users.insert_many(people)  # last: demo users mean the seed is complete
