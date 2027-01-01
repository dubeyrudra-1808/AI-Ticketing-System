from typing import Annotated, Literal

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pymongo.asynchronous.database import AsyncDatabase

from app.models.database import get_database
from app.models.ticket import (
    Comment,
    CommentCreate,
    DraftReply,
    ReviewCreate,
    SimilarTicket,
    StaffMember,
    Ticket,
    TicketCreate,
    TicketDetail,
    TicketPage,
    TicketPriority,
    TicketStatus,
    TicketType,
    TicketUpdate,
)
from app.models.user import UserInDB
from app.routes.auth import get_current_user
from app.services import ticket_service, triage_worker
from app.utils.rate_limit import RateLimiter

router = APIRouter(tags=["Tickets"])
created_tickets = RateLimiter(limit=20, window=3600)
drafted_replies = RateLimiter(limit=20, window=3600)


def require_staff(user: Annotated[UserInDB, Depends(get_current_user)]) -> UserInDB:
    if not ticket_service.is_staff(user):
        raise HTTPException(403, "Staff access required")
    return user


Db = Annotated[AsyncDatabase, Depends(get_database)]
User = Annotated[UserInDB, Depends(get_current_user)]
Staff = Annotated[UserInDB, Depends(require_staff)]


@router.post("/tickets", status_code=201)
async def create_ticket(data: TicketCreate, db: Db, user: User) -> Ticket:
    """Returns at once. Triage runs in the background."""
    if not created_tickets.allow(str(user.id)):
        raise HTTPException(429, "You can open 20 tickets per hour. Please try again later.")
    ticket = await ticket_service.create_ticket(db, data, user)
    triage_worker.wake()
    return ticket


@router.get("/tickets")
async def list_tickets(
    db: Db,
    user: User,
    status: TicketStatus | Literal["active"] | None = None,
    priority: TicketPriority | None = None,
    ticket_type: TicketType | None = None,
    assigned: Literal["me", "none"] | None = None,
    review: Literal["pending"] | None = None,
    q: Annotated[str | None, Query(max_length=200)] = None,
    sort: Literal["newest", "sla"] = "newest",
    page: Annotated[int, Query(ge=1, le=100_000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=100)] = 25,
) -> TicketPage:
    return await ticket_service.list_tickets(
        db,
        user,
        status=status,
        priority=priority,
        ticket_type=ticket_type,
        assigned=assigned,
        review=review,
        q=q,
        sort=sort,
        page=page,
        page_size=page_size,
    )


@router.get("/tickets/{ticket_id}")
async def get_ticket(ticket_id: str, db: Db, user: User) -> TicketDetail:
    return await ticket_service.get_detail(db, ticket_id, user)


@router.patch("/tickets/{ticket_id}")
async def update_ticket(
    ticket_id: str, data: TicketUpdate, db: Db, user: Staff, background: BackgroundTasks
) -> TicketDetail:
    await ticket_service.update_ticket(db, ticket_id, data, user, background)
    return await ticket_service.get_detail(db, ticket_id, user)


@router.post("/tickets/{ticket_id}/comments", status_code=201)
async def add_comment(ticket_id: str, data: CommentCreate, db: Db, user: User, background: BackgroundTasks) -> Comment:
    return await ticket_service.add_comment(db, ticket_id, data, user, background)


@router.post("/tickets/{ticket_id}/review")
async def review_ticket(
    ticket_id: str, data: ReviewCreate, db: Db, user: Staff, background: BackgroundTasks
) -> TicketDetail:
    await ticket_service.review_ticket(db, ticket_id, data, user, background)
    return await ticket_service.get_detail(db, ticket_id, user)


@router.get("/tickets/{ticket_id}/similar")
async def similar_tickets(ticket_id: str, db: Db, user: Staff) -> list[SimilarTicket]:
    return await ticket_service.similar_tickets(db, await ticket_service.get_visible(db, ticket_id, user))


@router.post("/tickets/{ticket_id}/draft-reply")
async def draft_reply(ticket_id: str, db: Db, user: Staff) -> DraftReply:
    ticket = await ticket_service.get_visible(db, ticket_id, user)
    if not drafted_replies.allow(str(user.id)):
        raise HTTPException(429, "You can draft 20 replies per hour. Please try again later.")
    return await ticket_service.draft_reply(db, ticket)


@router.get("/staff")
async def list_staff(db: Db, user: Staff) -> list[StaffMember]:
    return await ticket_service.list_staff(db)
