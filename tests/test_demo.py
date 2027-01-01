"""The demo data is invented, but the AI numbers in it must be measured."""

from collections import Counter
from datetime import UTC, datetime

import pytest

from app.config import settings
from app.services import demo_service, local_model
from app.services.demo_service import seed_demo
from app.services.stats_service import model_calibration

COLLECTIONS = ("users", "tickets", "comments", "events")


@pytest.fixture
async def demo(db):
    await seed_demo(db)
    return db


async def snapshot(db):
    return {name: await db[name].find().sort("_id", 1).to_list() for name in COLLECTIONS}


async def test_seed_builds_a_usable_demo(demo, client, make_user):
    data = await snapshot(demo)
    assert all(doc["demo"] is True for docs in data.values() for doc in docs)
    assert all(u["email"].endswith("@demo.example.com") for u in data["users"])
    assert Counter(u["role"] for u in data["users"]) == {"user": 1, "moderator": 4, "admin": 1}

    tickets, now = data["tickets"], datetime.now(UTC)
    assert {t["status"] for t in tickets} == {"open", "in_progress", "resolved", "closed"}
    assert len({t["number"] for t in tickets}) == len(tickets)
    assert all(t["created_at"] < now and (t["resolved_at"] or now) <= now for t in tickets)
    assert sum((t["triage"]["review"] or {}).get("state") == "pending" for t in tickets) >= 5
    replied = {c["ticket_id"] for c in data["comments"]}
    assert all(str(t["_id"]) in replied for t in tickets if t["status"] in ("resolved", "closed"))

    _, admin = await make_user("admin")
    overview = (await client.get("/api/stats/overview", headers=admin)).json()
    assert overview["sla_breached"] > 0
    page = (await client.get("/api/tickets?page_size=100", headers=admin)).json()
    assert page["total"] == len(tickets)
    detail = (await client.get(f"/api/tickets/{page['items'][-1]['id']}", headers=admin)).json()
    assert [e["kind"] for e in detail["events"]][:2] == ["created", "triaged"]


async def test_agreement_is_measured_not_invented(demo):
    labels = {row["title"]: row for row in demo_service.read_rows()}
    counted = []
    async for ticket in demo.tickets.find():
        triage = ticket["triage"]
        predicted = local_model.predict(ticket["title"], ticket["description"])
        assert triage["suggestion"]["priority"] == predicted.priority
        assert triage["confidence"] == pytest.approx(predicted.confidence)
        review = triage["review"]
        if review and review["state"] == "done":
            label = labels[ticket["title"]]
            right = (label["priority"], label["ticket_type"]) == (predicted.priority, predicted.ticket_type)
            assert review["agreed"] is right
            if review["reason"] in ("low_confidence", "audit"):
                counted.append(right)
    report = await model_calibration(demo, local_model.MODEL_NAME)
    assert report["reviewed"] == len(counted) >= settings.min_band_samples
    assert report["agreement"] == pytest.approx(sum(counted) / len(counted))


async def test_seeding_twice_changes_nothing(demo):
    before = await snapshot(demo)
    await seed_demo(demo)
    assert await snapshot(demo) == before


async def test_a_database_with_real_users_is_refused(db, make_user):
    await make_user()
    for reset in (False, True):
        with pytest.raises(RuntimeError, match="real users"):
            await seed_demo(db, reset=reset)
    assert await db.tickets.count_documents({}) == 0


async def test_reset_replaces_demo_data_only_and_repeats_the_same_story(demo):
    def story(data):
        return [
            (t["title"], t["status"], t["priority"], t["triage"]["decision"], t["triage"]["confidence"])
            for t in data["tickets"]
        ]

    before = await snapshot(demo)
    kept = (await demo.tickets.insert_one({"title": "real ticket", "status": "open"})).inserted_id
    await seed_demo(demo, reset=True)
    assert await demo.tickets.find_one({"_id": kept})
    await demo.tickets.delete_one({"_id": kept})
    after = await snapshot(demo)
    assert story(after) == story(before)
    assert not {t["_id"] for t in after["tickets"]} & {t["_id"] for t in before["tickets"]}


async def test_an_interrupted_seed_is_repaired(db):
    await db.tickets.insert_one({"title": "left over", "demo": True})
    await seed_demo(db)
    assert await db.tickets.find_one({"title": "left over"}) is None
