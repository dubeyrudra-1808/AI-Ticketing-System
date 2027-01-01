from datetime import UTC, datetime, timedelta

import pytest

from app.config import settings
from app.models.ticket import new_triage
from app.services.ai_service import ai_service

NOW = datetime.now(UTC)


def ticket(created_days_ago=0, triage=None, **fields):
    return {
        "title": "t",
        "description": "d",
        "status": "open",
        "priority": "medium",
        "created_by": "0" * 24,
        "assigned_to": None,
        "created_at": NOW - timedelta(days=created_days_ago),
        "triage": triage,
        **fields,
    }


def triaged(decision, latency_ms, model="model-a", confidence=0.95, review=None, agreed=None):
    result = {"state": "done", "model": model, "latency_ms": latency_ms, "confidence": confidence, "decision": decision}
    if review:
        state = "pending" if agreed is None else "done"
        result["review"] = {"reason": review, "state": state, "agreed": agreed, "reviewed_at": NOW}
    return ticket(triage=new_triage(NOW) | result)


async def test_overview(db, client, make_user):
    _, headers = await make_user("moderator")
    late, soon = NOW - timedelta(hours=1), NOW + timedelta(hours=1)
    await db.tickets.insert_many(
        [
            ticket(priority="urgent", sla_due_at=late),
            ticket(priority="urgent", sla_due_at=soon, first_response_at=NOW + timedelta(minutes=30)),
            ticket(status="in_progress", first_response_at=NOW + timedelta(minutes=10)),
            ticket(3, priority="urgent", status="resolved", resolved_at=NOW, sla_due_at=late),
            ticket(40, status="closed", first_response_at=NOW - timedelta(days=40) + timedelta(minutes=90)),
            triaged("review", 5, review="low_confidence"),
        ]
    )
    body = (await client.get("/api/stats/overview", headers=headers)).json()
    daily = body.pop("daily")
    assert body == {
        "total": 6,
        "by_status": {"open": 3, "in_progress": 1, "resolved": 1, "closed": 1},
        "by_priority": {"low": 0, "medium": 2, "high": 0, "urgent": 2},
        "sla_breached": 1,
        "needs_review": 1,
        "median_first_response_minutes": 30.0,
    }
    assert len(daily) == 14
    assert daily[-1] == {"date": NOW.date().isoformat(), "created": 4, "resolved": 1}
    assert daily[-4] == {"date": (NOW - timedelta(days=3)).date().isoformat(), "created": 1, "resolved": 0}
    assert sum(d["created"] for d in daily) == 5


async def test_ai_report(db, client, make_user):
    _, headers = await make_user("moderator")
    await db.tickets.insert_many(
        [
            *(triaged("review", 100, review="low_confidence", agreed=True) for _ in range(18)),
            triaged("auto", 100, review="audit", agreed=True),
            triaged("auto", 100, review="audit", agreed=False, confidence=0.3),
            triaged("auto", 100, review="voluntary", agreed=False),
            triaged("auto", 9000),
            triaged("review", 100, model="model-b", review="low_confidence"),
            ticket(triage=new_triage(NOW)),
            ticket(),
        ]
    )
    body = (await client.get("/api/stats/ai", headers=headers)).json()
    models = body.pop("models")
    assert body == {
        "provider": ai_service.provider,
        "ai_error": None,
        "active_model": ai_service.model_name,
        "target": settings.auto_target,
        "min_band_samples": settings.min_band_samples,
        "audit_rate": settings.audit_rate,
        "triaged": 23,
        "auto": 4,
        "overturned": 2,
        "latency_p50_ms": 100,
        "latency_p95_ms": 100,
    }
    assert [m["model"] for m in models] == ["model-a", "model-b"]
    assert (models[0]["reviewed"], models[0]["agreement"], models[0]["threshold"]) == (20, pytest.approx(19 / 20), 0.9)
    assert (models[1]["reviewed"], models[1]["agreement"], models[1]["threshold"]) == (0, None, None)
    assert len(models[0]["bands"]) == 6


async def test_empty_database(client, make_user):
    _, headers = await make_user("admin")
    overview = (await client.get("/api/stats/overview", headers=headers)).json()
    assert (overview["total"], overview["median_first_response_minutes"]) == (0, None)
    report = (await client.get("/api/stats/ai", headers=headers)).json()
    assert (report["triaged"], report["latency_p95_ms"], report["models"]) == (0, None, [])


async def test_customers_get_no_statistics(client, make_user):
    _, headers = await make_user()
    for path in ("overview", "ai"):
        assert (await client.get(f"/api/stats/{path}", headers=headers)).status_code == 403
