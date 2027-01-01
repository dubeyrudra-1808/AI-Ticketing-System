import asyncio
import logging
import secrets
from contextlib import asynccontextmanager

import pymongo
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pymongo.errors import PyMongoError

from app.config import settings
from app.models.database import close_mongo_connection, connect_to_mongo, get_database
from app.routes import admin, auth, stats, tickets
from app.services import email_service, triage_worker
from app.services.ai_service import ai_service
from app.services.demo_service import seed_demo

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
# Only our own logger: at DEBUG, pymongo logs whole documents and that includes customer data.
logging.getLogger("app").setLevel(logging.DEBUG if settings.debug else logging.INFO)
logger = logging.getLogger(__name__)

WORKER_STOP_SECONDS = 25


def ensure_secret_key() -> None:
    key = settings.secret_key
    if len(key) >= 32 and not key.startswith("your-secret-key"):
        return
    if not settings.demo_mode:
        raise RuntimeError(
            "SECRET_KEY must be a random value of at least 32 characters. Generate one with: "
            'python -c "import secrets; print(secrets.token_urlsafe(48))"'
        )
    settings.secret_key = secrets.token_urlsafe(48)
    logger.warning("Demo mode: using a random SECRET_KEY, sessions end when this process stops")


async def _stop_worker(worker: asyncio.Task, stop: asyncio.Event) -> None:
    stop.set()
    triage_worker.wake()
    try:
        await asyncio.wait_for(worker, WORKER_STOP_SECONDS)
    except TimeoutError:
        logger.warning("Triage worker did not finish in time; its ticket is retried when the lease expires")


@asynccontextmanager
async def lifespan(app: FastAPI):
    ensure_secret_key()
    try:
        await connect_to_mongo()
        db = get_database()
        if settings.demo_mode:
            await seed_demo(db)  # refuses a database with real users; does nothing when the demo data is there
        if settings.run_worker:
            stop = asyncio.Event()
            worker = asyncio.create_task(triage_worker.run_forever(db, stop))
        yield
        if settings.run_worker:
            await _stop_worker(worker, stop)
    finally:
        await close_mongo_connection()


app = FastAPI(
    title=settings.app_name,
    description="Support tickets with AI triage that has to earn the right to act.",
    version="2.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[origin.strip() for origin in settings.cors_origins.split(",") if origin.strip()],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

for module in (auth, tickets, admin, stats):
    app.include_router(module.router, prefix="/api")


@app.get("/api/config", tags=["System"])
async def public_config():
    return {
        "app_name": settings.app_name,
        "demo_mode": settings.demo_mode,
        "email_enabled": email_service.enabled(),
        "ai_provider": ai_service.provider,
        "ai_model": ai_service.model_name,
    }


@app.get("/health", tags=["System"])
async def health():
    return {"status": "ok"}


@app.get("/ready", tags=["System"])
async def ready():
    try:
        with pymongo.timeout(2):
            await get_database().command("ping")
    except PyMongoError as exc:
        raise HTTPException(503, "Database unavailable") from exc
    return {"status": "ready"}
