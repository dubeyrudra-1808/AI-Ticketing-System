from datetime import UTC, datetime

from bson import ObjectId
from fastapi import APIRouter, Depends, HTTPException, status

from app.config import settings
from app.models.database import get_database
from app.models.ticket import ACTIVE_STATUSES, new_triage
from app.models.user import UserInDB, UserResponse, UserRole, UserUpdate
from app.routes.auth import get_current_user
from app.services import triage_worker
from app.services.auth_service import auth_service

router = APIRouter(prefix="/admin", tags=["Admin"])

# What versions without a triage queue wrote when the AI call failed.
OLD_FAILURE_NOTE = "AI analysis unavailable. Please review manually."


def require_admin(current_user: UserInDB = Depends(get_current_user)) -> UserInDB:
    if current_user.role != UserRole.ADMIN:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Admin access required")
    return current_user


@router.get("/users", response_model=list[UserResponse], dependencies=[Depends(require_admin)])
async def list_users():
    return await auth_service.get_all_users()


@router.patch("/users/{user_id}", response_model=UserResponse)
async def update_user(user_id: str, data: UserUpdate, admin: UserInDB = Depends(require_admin)):
    if settings.demo_mode:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Users cannot be changed in demo mode")
    if not ObjectId.is_valid(user_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    target = ObjectId(user_id)
    changes = data.model_dump(exclude_none=True)
    if target == admin.id and (changes.get("role", UserRole.ADMIN) != UserRole.ADMIN or data.is_active is False):
        raise HTTPException(status.HTTP_409_CONFLICT, "You cannot demote or deactivate yourself")
    user = await auth_service.update_user(target, changes)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "User not found")
    return user


@router.post("/rerun-ai", dependencies=[Depends(require_admin)])
async def rerun_ai() -> dict[str, int]:
    """Put tickets the AI never managed to triage back in the queue."""
    result = await get_database().tickets.update_many(
        {
            "status": {"$in": ACTIVE_STATUSES},
            "$or": [
                # A failed ticket somebody already reviewed keeps the human's values.
                {"triage.state": "failed", "triage.review.state": {"$ne": "done"}},
                {"triage": None, "ai_notes": OLD_FAILURE_NOTE},
            ],
        },
        {"$set": {"triage": new_triage(datetime.now(UTC))}},
    )
    triage_worker.wake()
    return {"requeued": result.modified_count}
