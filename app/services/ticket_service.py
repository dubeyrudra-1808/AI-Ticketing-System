"""Ticket lifecycle: who may see and change what, assignment, and the human side of the review loop."""

import math
import re
from collections import Counter
from datetime import UTC, datetime, timedelta

from bson import ObjectId
from fastapi import BackgroundTasks, HTTPException
from pymongo import ReturnDocument

from app.config import settings
from app.models.ticket import (
    ACTIVE_STATUSES,
    Comment,
    CommentCreate,
    DraftReply,
    DraftSource,
    Event,
    ReviewCreate,
    SimilarTicket,
    StaffMember,
    Ticket,
    TicketCreate,
    TicketDetail,
    TicketPage,
    TicketUpdate,
    new_triage,
)
from app.services import email_service
from app.services.ai_service import ai_service

STAFF_ROLES = ["moderator", "admin"]
MIN_SIMILARITY = 0.15
STOPWORDS = frozenset(
    "a an and are as at be been but by can do for from get has have how i if in is it its me my no not of on or our "
    "please so that the them then there this to up us was we what when which will with you your".split()
)


def utcnow() -> datetime:
    return datetime.now(UTC)


def is_staff(user) -> bool:
    return user.role in STAFF_ROLES


def display_name(user: dict) -> str:
    return user.get("full_name") or user["username"]


def sla_due(created_at: datetime, priority: str) -> datetime:
    return created_at + timedelta(hours=settings.sla_hours[priority])


def sla_breached(ticket: dict) -> bool:
    due = ticket.get("sla_due_at")
    stopped = ticket.get("resolved_at") or (utcnow() if ticket["status"] in ACTIVE_STATUSES else None)
    return bool(due and stopped and stopped > due)


def demo_flag(ticket: dict) -> dict:
    return {"demo": True} if ticket.get("demo") else {}


def event_doc(ticket: dict, actor, kind: str, data: dict, at: datetime) -> dict:
    """One audit trail entry. actor None = the triage worker."""
    return {
        "ticket_id": str(ticket["_id"]),
        "actor_id": str(actor.id) if actor else None,
        "actor_name": (actor.full_name or actor.username) if actor else "AI triage",
        "kind": kind,
        "data": data,
        "created_at": at,
        **demo_flag(ticket),
    }


async def add_events(db, ticket: dict, actor, events: list[tuple[str, dict]]) -> None:
    # shortcut: written after the change, not in one transaction; use a session if the log must survive a crash between.
    if events:
        now = utcnow()
        await db.events.insert_many([event_doc(ticket, actor, kind, data, now) for kind, data in events])


# --- reading ---


async def get_visible(db, ticket_id: str, user) -> dict:
    """The ticket document, or 404 when it is missing or not the user's to see (never 403: that reveals it exists)."""
    ticket = await db.tickets.find_one({"_id": ObjectId(ticket_id)}) if ObjectId.is_valid(ticket_id) else None
    if ticket is None or not (is_staff(user) or ticket["created_by"] == str(user.id)):
        raise HTTPException(404, "Ticket not found")
    return ticket


async def present(db, tickets: list[dict], user) -> list[Ticket]:
    """API objects, with names filled in by one query and AI output removed for customers."""
    ids = {t.get(field) for t in tickets for field in ("created_by", "assigned_to")}
    people = db.users.find(
        {"_id": {"$in": [ObjectId(i) for i in ids if i and ObjectId.is_valid(i)]}}, {"full_name": 1, "username": 1}
    )
    names = {str(p["_id"]): display_name(p) async for p in people}
    hidden = {} if is_staff(user) else {"triage": None, "ai_notes": None, "required_skills": []}
    return [
        Ticket(
            **{
                **t,
                "id": str(t["_id"]),
                "created_by_name": names.get(t["created_by"]),
                "assigned_to_name": names.get(t.get("assigned_to")),
                "sla_breached": sla_breached(t),
                **hidden,
            }
        )
        for t in tickets
    ]


async def get_detail(db, ticket_id: str, user) -> TicketDetail:
    ticket = await get_visible(db, ticket_id, user)
    of_ticket = {"ticket_id": str(ticket["_id"])}
    oldest_first = [("created_at", 1), ("_id", 1)]
    visible = of_ticket if is_staff(user) else {**of_ticket, "internal": False}
    comments = await db.comments.find(visible).sort(oldest_first).to_list()
    events = await db.events.find(of_ticket).sort(oldest_first).to_list() if is_staff(user) else []
    [base] = await present(db, [ticket], user)
    return TicketDetail(
        **base.model_dump(),
        comments=[Comment(**c, id=str(c["_id"])) for c in comments],
        events=[Event(**e, id=str(e["_id"])) for e in events],
    )


async def list_tickets(
    db,
    user,
    *,
    status: str | None = None,
    priority: str | None = None,
    ticket_type: str | None = None,
    assigned: str | None = None,
    review: str | None = None,
    q: str | None = None,
    sort: str = "newest",
    page: int = 1,
    page_size: int = 25,
) -> TicketPage:
    me = str(user.id)
    if user.role == "admin":
        scope = {}
    elif user.role == "moderator":
        scope = {"assigned_to": {"$in": [None, me]}}
    else:
        scope = {"created_by": me}

    where = [scope]
    if status == "active":
        status = {"$in": ACTIVE_STATUSES}
    where += [{k: v} for k, v in (("status", status), ("priority", priority), ("ticket_type", ticket_type)) if v]
    if assigned:
        where.append({"assigned_to": me if assigned == "me" else None})
    if review:
        if not is_staff(user):
            raise HTTPException(403, "Only staff can see the review queue")
        where.append({"triage.review.state": "pending"})
    if q:
        # shortcut: substring match scans the user's scope; switch to the ticket_text index past ~100k tickets.
        text = {"$regex": re.escape(q), "$options": "i"}
        number = re.fullmatch(r"#?(\d{1,9})", q)
        by_number = [{"number": int(number[1])}] if number else []
        where.append({"$or": [{"title": text}, {"description": text}, *by_number]})
    query = {"$and": where}

    order: list[dict] = [{"$sort": {"created_at": -1, "_id": -1}}]
    if review:
        # No suggestion (failed triage) ranks -1: a ticket nobody has looked at yet comes first.
        rank = {"$indexOfArray": [["urgent", "high", "medium", "low"], "$triage.suggestion.priority"]}
        order = [{"$addFields": {"_rank": rank}}, {"$sort": {"_rank": 1, "created_at": 1, "_id": 1}}]
    elif sort == "sla":
        running = {"$and": [{"$in": ["$status", ACTIVE_STATUSES]}, {"$gt": ["$sla_due_at", None]}]}
        rank = {"$cond": [running, 0, 1]}
        order = [{"$addFields": {"_rank": rank}}, {"$sort": {"_rank": 1, "sla_due_at": 1, "_id": 1}}]

    cursor = await db.tickets.aggregate(
        [{"$match": query}, *order, {"$skip": (page - 1) * page_size}, {"$limit": page_size}]
    )
    return TicketPage(
        items=await present(db, await cursor.to_list(), user),
        total=await db.tickets.count_documents(query),
        page=page,
        page_size=page_size,
    )


# --- assignment ---


async def active_staff(db) -> list[dict]:
    return await db.users.find({"role": {"$in": STAFF_ROLES}, "is_active": {"$ne": False}}).sort("_id", 1).to_list()


async def open_counts(db) -> dict[str, int]:
    cursor = await db.tickets.aggregate(
        [
            {"$match": {"status": {"$in": ACTIVE_STATUSES}, "assigned_to": {"$ne": None}}},
            {"$group": {"_id": "$assigned_to", "n": {"$sum": 1}}},
        ]
    )
    return {row["_id"]: row["n"] async for row in cursor}


def pick_assignee(staff: list[dict], load: dict[str, int], skills: list[str]) -> dict | None:
    """Moderator with most of the required skills, then fewest open tickets. No match: least loaded admin."""
    wanted = [s.lower() for s in skills if s]

    def matched(person: dict) -> int:
        has = [s.lower() for s in person.get("skills") or []]
        return sum(any(w in h for h in has) for w in wanted)

    def open_tickets(person: dict) -> int:
        return load.get(str(person["_id"]), 0)

    moderators = [p for p in staff if p["role"] == "moderator" and matched(p)]
    if moderators:
        return min(moderators, key=lambda p: (-matched(p), open_tickets(p)))
    return min((p for p in staff if p["role"] == "admin"), key=open_tickets, default=None)


async def find_assignee(db, skills: list[str]) -> dict | None:
    return pick_assignee(await active_staff(db), await open_counts(db), skills)


async def list_staff(db) -> list[StaffMember]:
    load = await open_counts(db)
    return [
        StaffMember(
            id=str(p["_id"]),
            name=display_name(p),
            role=p["role"],
            skills=p.get("skills") or [],
            open_tickets=load.get(str(p["_id"]), 0),
        )
        for p in await active_staff(db)
    ]


# --- changing ---


async def reserve_numbers(db, count: int = 1) -> int:
    """Atomically take `count` consecutive ticket numbers. Returns the first."""
    counter = await db.counters.find_one_and_update(
        {"_id": "tickets"}, {"$inc": {"seq": count}}, upsert=True, return_document=ReturnDocument.AFTER
    )
    return counter["seq"] - count + 1


async def create_ticket(db, data: TicketCreate, user) -> Ticket:
    """Insert the ticket together with its triage job: one document, so a crash cannot lose the job."""
    now = utcnow()
    ticket = {
        "number": await reserve_numbers(db),
        "title": data.title,
        "description": data.description,
        "status": "open",
        "priority": "medium",
        "ticket_type": None,
        "required_skills": [],
        "ai_notes": None,
        "created_by": str(user.id),
        "assigned_to": None,
        "created_at": now,
        "updated_at": now,
        "first_response_at": None,
        "resolved_at": None,
        "sla_due_at": sla_due(now, "medium"),
        "triage": new_triage(now),
        **({"demo": True} if user.demo else {}),
    }
    await db.tickets.insert_one(ticket)
    await add_events(db, ticket, user, [("created", {})])
    return (await present(db, [ticket], user))[0]


def _notify(background: BackgroundTasks, assignee: dict | None, ticket: dict, actor) -> None:
    if assignee and str(assignee["_id"]) != str(actor.id):
        background.add_task(email_service.send_assignment, assignee["email"], ticket)


async def _email_of(db, user_id: str | None, actor) -> str | None:
    """Where to tell this person what the actor did. None for nobody, the actor, or a closed account."""
    if not user_id or user_id == str(actor.id) or not ObjectId.is_valid(user_id):
        return None
    person = await db.users.find_one({"_id": ObjectId(user_id), "is_active": {"$ne": False}}, {"email": 1})
    return person and person["email"]


async def update_ticket(db, ticket_id: str, update: TicketUpdate, user, background: BackgroundTasks) -> None:
    ticket = await get_visible(db, ticket_id, user)
    now = utcnow()
    sent = update.model_dump(mode="json", exclude_unset=True)
    changes = {**sent, "updated_at": now}

    assignee = None
    if sent.get("assigned_to") is not None:
        assignee = next((p for p in await active_staff(db) if str(p["_id"]) == sent["assigned_to"]), None)
        if assignee is None:
            raise HTTPException(422, "assigned_to must be an active moderator or admin")
    if "priority" in sent:
        changes["sla_due_at"] = sla_due(ticket["created_at"], sent["priority"])
    if sent.get("status") in ACTIVE_STATUSES:
        changes["resolved_at"] = None
    elif sent.get("status") == "resolved" and not ticket.get("resolved_at"):
        changes["resolved_at"] = now

    # The permission is part of the filter: another moderator may take the ticket between our read and this write.
    target = {"_id": ticket["_id"]}
    if user.role == "moderator":
        target["assigned_to"] = {"$in": [None, str(user.id)]}

    before = None
    if sent.keys() & {"priority", "ticket_type", "assigned_to"} or sent.get("status") in ("resolved", "closed"):
        # A human decision ends a waiting or running triage in the same write, so a worker can never undo it.
        before = await db.tickets.find_one_and_update(
            {**target, "triage.state": {"$in": ["queued", "running"]}},
            {"$set": {**changes, "triage.state": "done", "triage.lease_until": None}},
        )
    before = before or await db.tickets.find_one_and_update(target, {"$set": changes})
    if before is None:
        raise HTTPException(403, "This ticket is assigned to someone else")

    kinds = {"status": "status_changed", "priority": "priority_changed", "ticket_type": "type_changed"}
    events = [
        (kind, {"from": before.get(field), "to": sent[field]})
        for field, kind in kinds.items()
        if field in sent and sent[field] != before.get(field)
    ]
    if "assigned_to" in sent and sent["assigned_to"] != before.get("assigned_to"):
        events.append(("assigned", {"to": display_name(assignee) if assignee else None}))
        _notify(background, assignee, {**before, **changes}, user)
    finished = sent.get("status") in ("resolved", "closed") and sent["status"] != before.get("status")
    if finished and (to := await _email_of(db, ticket["created_by"], user)):
        background.add_task(email_service.send_finished, to, ticket, sent["status"])
    await add_events(db, ticket, user, events)


async def review_ticket(db, ticket_id: str, final: ReviewCreate, user, background: BackgroundTasks) -> None:
    """Record what a human decided, and whether the AI had suggested the same."""
    ticket = await get_visible(db, ticket_id, user)
    if user.role == "moderator" and ticket.get("assigned_to") not in (None, str(user.id)):
        raise HTTPException(403, "This ticket is assigned to someone else")
    triage = ticket.get("triage") or {}
    suggestion = triage.get("suggestion")
    review = triage.get("review") or {"reason": "voluntary"}
    if review.get("state") == "done":
        raise HTTPException(409, "This ticket was already reviewed")

    now = utcnow()
    decided = final.model_dump(mode="json")
    agreed = all(suggestion[k] == v for k, v in decided.items()) if suggestion else None
    review = {
        "reason": review["reason"],
        "state": "done",
        "agreed": agreed,
        "reviewer_id": str(user.id),
        "reviewed_at": now,
    }
    done = {"state": "done", "lease_until": None, "review": review}
    changes = {
        **decided,
        "sla_due_at": sla_due(ticket["created_at"], decided["priority"]),
        "updated_at": now,
        # Old rows have no triage at all, and Mongo cannot $set a field inside null.
        **({f"triage.{k}": v for k, v in done.items()} if triage else {"triage": {**new_triage(now), **done}}),
    }
    skills = ticket.get("required_skills") or []
    if suggestion:
        changes["required_skills"] = skills = suggestion["required_skills"]
    assignee = None
    if not ticket.get("assigned_to") and ticket["status"] in ACTIVE_STATUSES:
        assignee = await find_assignee(db, skills)
        if assignee:
            changes["assigned_to"] = str(assignee["_id"])

    updated = await db.tickets.find_one_and_update(
        {
            "_id": ticket["_id"],
            "assigned_to": ticket.get("assigned_to"),
            # `agreed` was computed against this suggestion. If triage finished since, the reviewer never saw it.
            "triage.suggestion": suggestion,
            "triage.review.state": {"$ne": "done"},
        },
        {"$set": changes},
        return_document=ReturnDocument.AFTER,
    )
    if updated is None:
        raise HTTPException(409, "This ticket changed while you were reviewing it. Reload and try again.")

    events = [("reviewed", {**decided, "reason": review["reason"], "agreed": agreed})]
    if assignee:
        events.append(("assigned", {"to": display_name(assignee)}))
    _notify(background, assignee, updated, user)
    await add_events(db, ticket, user, events)


async def add_comment(db, ticket_id: str, data: CommentCreate, user, background: BackgroundTasks) -> Comment:
    ticket = await get_visible(db, ticket_id, user)
    if not is_staff(user):
        if data.internal:
            raise HTTPException(403, "Only staff can write internal notes")
        if ticket["status"] == "closed":
            raise HTTPException(409, "This ticket is closed. Please open a new one.")

    now = utcnow()
    comment = {
        "ticket_id": str(ticket["_id"]),
        "author_id": str(user.id),
        "author_name": user.full_name or user.username,
        "author_role": user.role.value,
        "body": data.body,
        "internal": data.internal,
        "created_at": now,
        **demo_flag(ticket),
    }
    await db.comments.insert_one(comment)
    await db.tickets.update_one({"_id": ticket["_id"]}, {"$set": {"updated_at": now}})
    if not is_staff(user):
        reopened = await db.tickets.update_one(
            {"_id": ticket["_id"], "status": "resolved"}, {"$set": {"status": "open", "resolved_at": None}}
        )
        if reopened.modified_count:
            await add_events(db, ticket, user, [("status_changed", {"from": "resolved", "to": "open"})])
    elif not data.internal:
        await db.tickets.update_one(
            {"_id": ticket["_id"], "first_response_at": None}, {"$set": {"first_response_at": now}}
        )
    if not data.internal:
        reader = ticket["created_by"] if is_staff(user) else ticket.get("assigned_to")
        if to := await _email_of(db, reader, user):
            background.add_task(email_service.send_reply, to, ticket, comment["author_name"], data.body)
    return Comment(**comment, id=str(comment["_id"]))


# --- answering ---


def _tokens(ticket: dict) -> Counter:
    words = re.findall(r"\w+", f"{ticket['title']} {ticket['description']}".lower())
    return Counter(w for w in words if w not in STOPWORDS)


def _weigh_by_rarity(documents: list[Counter]) -> list[dict[str, float]]:
    """TF-IDF. Without it, two tickets look alike because both say "login" and "page"."""
    found_in = Counter(w for d in documents for w in d)
    return [{w: n * math.log(1 + len(documents) / found_in[w]) for w, n in d.items()} for d in documents]


def _cosine(a: dict[str, float], b: dict[str, float]) -> float:
    norm = math.sqrt(sum(n * n for n in a.values()) * sum(n * n for n in b.values()))
    return sum(n * b.get(w, 0) for w, n in a.items()) / norm if norm else 0.0


async def similar_tickets(db, ticket: dict) -> list[SimilarTicket]:
    # `"` and `-` are operators inside $search.
    words = re.sub(r'["-]', " ", f"{ticket['title']} {ticket['description'][:1000]}")
    candidates = (
        await db.tickets.find(
            {"$text": {"$search": words}, "_id": {"$ne": ticket["_id"]}, "status": {"$in": ["resolved", "closed"]}}
        )
        .sort([("relevance", {"$meta": "textScore"})])
        .limit(20)
        .to_list()
    )
    mine, *others = _weigh_by_rarity([_tokens(t) for t in (ticket, *candidates)])
    scores = [_cosine(mine, other) for other in others]
    scored = sorted(zip(scores, candidates, strict=True), key=lambda pair: -pair[0])
    best = [(score, c) for score, c in scored[:3] if score >= MIN_SIMILARITY]

    replies = db.comments.find(
        {
            "ticket_id": {"$in": [str(c["_id"]) for _, c in best]},
            "internal": False,
            "author_role": {"$in": STAFF_ROLES},
        }
    ).sort("created_at", 1)
    resolutions = {r["ticket_id"]: r["body"] async for r in replies}  # the last reply wins
    return [
        SimilarTicket(
            id=str(c["_id"]),
            number=c.get("number"),
            title=c["title"],
            status=c["status"],
            score=round(score, 2),
            resolution=resolutions.get(str(c["_id"])),
        )
        for score, c in best
    ]


async def draft_reply(db, ticket: dict) -> DraftReply:
    sources = [s for s in await similar_tickets(db, ticket) if s.resolution and s.number]
    # Internal notes stay out: the draft is written to the customer.
    thread = (
        await db.comments.find({"ticket_id": str(ticket["_id"]), "internal": False})
        .sort("created_at", -1)
        .limit(20)
        .to_list()
    )
    conversation = [f"{'Customer' if c['author_role'] == 'user' else 'Support'}: {c['body']}" for c in reversed(thread)]
    draft, model = await ai_service.draft_reply(
        ticket["title"],
        ticket["description"],
        conversation,
        [s.model_dump(include={"number", "title", "resolution"}) for s in sources],
    )
    return DraftReply(draft=draft, model=model, sources=[DraftSource(**s.model_dump()) for s in sources])
