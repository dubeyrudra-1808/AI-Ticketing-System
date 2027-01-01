"""Dashboard numbers, and the evidence the triage threshold is learned from."""

from datetime import timedelta

from app.config import settings
from app.models.ticket import ACTIVE_STATUSES, TicketPriority, TicketStatus
from app.services.ai_service import ai_service
from app.services.calibration import calibrate
from app.services.ticket_service import utcnow

DAYS = 14


async def model_calibration(db, model: str) -> dict:
    """calibrate() over this model's reviews: the worker decides with it, /stats/ai shows it."""
    # Voluntary corrections are left out: people correct mistakes, they do not report hits.
    # shortcut: the newest 2000 reviews, read on every triage; cache per model if triage volume makes this show up.
    reviews = (
        db.tickets.find(
            {
                "triage.model": model,
                "triage.review.state": "done",
                "triage.review.reason": {"$in": ["low_confidence", "audit"]},
                "triage.review.agreed": {"$ne": None},
            },
            {"triage.confidence": 1, "triage.review.agreed": 1},
        )
        .sort("triage.review.reviewed_at", -1)
        .limit(2000)
    )
    samples = [(t["triage"]["confidence"], t["triage"]["review"]["agreed"]) async for t in reviews]
    return calibrate(samples, target=settings.auto_target, min_samples=settings.min_band_samples)


async def overview(db) -> dict:
    now = utcnow()
    first_day = (now - timedelta(days=DAYS - 1)).replace(hour=0, minute=0, second=0, microsecond=0)
    active = {"status": {"$in": ACTIVE_STATUSES}}

    def per_day(field: str) -> list[dict]:
        day = {"$dateToString": {"format": "%Y-%m-%d", "date": f"${field}"}}
        return [{"$match": {field: {"$gte": first_day}}}, {"$group": {"_id": day, "n": {"$sum": 1}}}]

    response_ms = {"$subtract": ["$first_response_at", "$created_at"]}
    facets = {
        "by_status": [{"$group": {"_id": "$status", "n": {"$sum": 1}}}],
        "by_priority": [{"$match": active}, {"$group": {"_id": "$priority", "n": {"$sum": 1}}}],
        "sla_breached": [{"$match": {**active, "sla_due_at": {"$lt": now}}}, {"$count": "n"}],
        "needs_review": [{"$match": {"triage.review.state": "pending"}}, {"$count": "n"}],
        "first_response": [
            {"$match": {"first_response_at": {"$ne": None}}},
            {"$group": {"_id": None, "n": {"$median": {"input": response_ms, "method": "approximate"}}}},
        ],
        "created": per_day("created_at"),
        "resolved": per_day("resolved_at"),
    }
    cursor = await db.tickets.aggregate([{"$facet": facets}])
    n = {name: {row.get("_id"): row["n"] for row in rows} for name, rows in (await cursor.next()).items()}
    median_ms = n["first_response"].get(None)
    days = [(first_day + timedelta(days=i)).date().isoformat() for i in range(DAYS)]
    return {
        "total": sum(n["by_status"].values()),
        "by_status": {s.value: n["by_status"].get(s, 0) for s in TicketStatus},
        "by_priority": {p.value: n["by_priority"].get(p, 0) for p in TicketPriority},
        "sla_breached": n["sla_breached"].get(None, 0),
        "needs_review": n["needs_review"].get(None, 0),
        "median_first_response_minutes": None if median_ms is None else round(median_ms / 60_000, 1),
        "daily": [{"date": d, "created": n["created"].get(d, 0), "resolved": n["resolved"].get(d, 0)} for d in days],
    }


async def ai_report(db) -> dict:
    auto = {"$eq": ["$triage.decision", "auto"]}
    overturned = {"$and": [auto, {"$eq": ["$triage.review.agreed", False]}]}
    triaged = {"triage.model": {"$ne": None}}
    cursor = await db.tickets.aggregate(
        [
            {"$match": triaged},
            {
                "$group": {
                    "_id": None,
                    "triaged": {"$sum": 1},
                    "auto": {"$sum": {"$cond": [auto, 1, 0]}},
                    "overturned": {"$sum": {"$cond": [overturned, 1, 0]}},
                    "latency": {
                        "$percentile": {"input": "$triage.latency_ms", "p": [0.5, 0.95], "method": "approximate"}
                    },
                }
            },
        ]
    )
    rows = await cursor.to_list()
    totals = rows[0] if rows else {"triaged": 0, "auto": 0, "overturned": 0, "latency": [None, None]}
    return {
        "provider": ai_service.provider,
        "active_model": ai_service.model_name,
        "ai_error": ai_service.error,
        "target": settings.auto_target,
        "min_band_samples": settings.min_band_samples,
        "audit_rate": settings.audit_rate,
        "triaged": totals["triaged"],
        "auto": totals["auto"],
        "overturned": totals["overturned"],
        "latency_p50_ms": totals["latency"][0],
        "latency_p95_ms": totals["latency"][1],
        "models": [
            {"model": m, **await model_calibration(db, m)} for m in await db.tickets.distinct("triage.model", triaged)
        ],
    }
