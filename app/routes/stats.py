from fastapi import APIRouter, Depends

from app.routes.tickets import Db, require_staff
from app.services import stats_service

router = APIRouter(prefix="/stats", tags=["Statistics"], dependencies=[Depends(require_staff)])


@router.get("/overview")
async def overview(db: Db) -> dict:
    return await stats_service.overview(db)


@router.get("/ai")
async def ai_report(db: Db) -> dict:
    """What the AI did, and how often each confidence band was right, per model."""
    return await stats_service.ai_report(db)
