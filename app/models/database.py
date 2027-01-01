import logging

from pymongo import AsyncMongoClient, IndexModel
from pymongo.asynchronous.database import AsyncDatabase

from app.config import settings

logger = logging.getLogger(__name__)


class MongoDB:
    client: AsyncMongoClient | None = None
    database: AsyncDatabase | None = None


mongodb = MongoDB()


async def connect_to_mongo() -> None:
    mongodb.client = AsyncMongoClient(settings.mongodb_url, tz_aware=True)
    mongodb.database = mongodb.client.get_default_database("ai_ticket_system")
    await create_indexes()
    logger.info("Connected to MongoDB")


async def close_mongo_connection() -> None:
    if mongodb.client is not None:
        await mongodb.client.close()
        mongodb.client = mongodb.database = None


async def create_indexes() -> None:
    """Safe to run on a database created by older versions: same names, no new unique index."""
    db = get_database()
    await db.users.create_indexes([IndexModel("email", unique=True), IndexModel("username", unique=True)])
    await db.tickets.create_indexes(
        [
            IndexModel("created_by"),
            IndexModel("assigned_to"),
            IndexModel("status"),
            IndexModel("priority"),
            IndexModel("created_at"),
            IndexModel(
                [("title", "text"), ("description", "text")],
                weights={"title": 3, "description": 1},
                name="ticket_text",
            ),
            IndexModel([("triage.state", 1), ("triage.run_at", 1)]),
            IndexModel("triage.review.state"),
        ]
    )
    await db.comments.create_index("ticket_id")
    await db.events.create_index("ticket_id")


def get_database() -> AsyncDatabase:
    if mongodb.database is None:
        raise RuntimeError("MongoDB not connected. Call connect_to_mongo() first.")
    return mongodb.database
