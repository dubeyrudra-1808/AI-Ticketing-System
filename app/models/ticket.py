from datetime import datetime
from enum import Enum
from typing import Annotated, Any

from pydantic import BaseModel, StringConstraints


class TicketStatus(str, Enum):
    OPEN = "open"
    IN_PROGRESS = "in_progress"
    RESOLVED = "resolved"
    CLOSED = "closed"


class TicketPriority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    URGENT = "urgent"


class TicketType(str, Enum):
    BUG = "bug"
    FEATURE = "feature"
    SUPPORT = "support"
    TECHNICAL = "technical"
    OTHER = "other"


ACTIVE_STATUSES = [TicketStatus.OPEN.value, TicketStatus.IN_PROGRESS.value]


def new_triage(run_at: datetime) -> dict:
    """The `triage` part of a ticket document: a job waiting in the queue."""
    return {
        "state": "queued",
        "attempts": 0,
        "run_at": run_at,
        "lease_until": None,
        "error": None,
        "model": None,
        "latency_ms": None,
        "confidence": None,
        "suggestion": None,
        "decision": None,
        "review": None,
    }


def _text(min_length: int, max_length: int):
    return StringConstraints(strip_whitespace=True, min_length=min_length, max_length=max_length)


class TicketCreate(BaseModel):
    title: Annotated[str, _text(3, 200)]
    description: Annotated[str, _text(1, 10_000)]


class TicketUpdate(BaseModel):
    # The None defaults mean "not sent". Only assigned_to accepts an explicit null (= unassign).
    status: TicketStatus = None
    priority: TicketPriority = None
    ticket_type: TicketType = None
    assigned_to: str | None = None


class CommentCreate(BaseModel):
    body: Annotated[str, _text(1, 5000)]
    internal: bool = False


class ReviewCreate(BaseModel):
    priority: TicketPriority
    ticket_type: TicketType


class TriageSuggestion(BaseModel):
    priority: str
    ticket_type: str
    required_skills: list[str] = []
    notes: str = ""


class TriageReview(BaseModel):
    reason: str
    state: str
    agreed: bool | None = None
    reviewer_id: str | None = None
    reviewed_at: datetime | None = None


class Triage(BaseModel):
    state: str
    model: str | None = None
    confidence: float | None = None
    latency_ms: int | None = None
    suggestion: TriageSuggestion | None = None
    decision: str | None = None
    review: TriageReview | None = None


class Ticket(BaseModel):
    """API shape. Every field added after the first release has a default, so old rows load."""

    id: str
    number: int | None = None
    title: str
    description: str
    status: str
    priority: str
    ticket_type: str | None = None
    required_skills: list[str] = []
    ai_notes: str | None = None
    created_by: str
    created_by_name: str | None = None
    assigned_to: str | None = None
    assigned_to_name: str | None = None
    created_at: datetime
    updated_at: datetime | None = None
    first_response_at: datetime | None = None
    resolved_at: datetime | None = None
    sla_due_at: datetime | None = None
    sla_breached: bool = False
    triage: Triage | None = None


class Comment(BaseModel):
    id: str
    author_id: str
    author_name: str
    author_role: str
    body: str
    internal: bool
    created_at: datetime


class Event(BaseModel):
    id: str
    actor_name: str
    kind: str
    data: dict[str, Any] = {}
    created_at: datetime


class TicketDetail(Ticket):
    comments: list[Comment] = []
    events: list[Event] = []


class TicketPage(BaseModel):
    items: list[Ticket]
    total: int
    page: int
    page_size: int


class StaffMember(BaseModel):
    id: str
    name: str
    role: str
    skills: list[str]
    open_tickets: int


class SimilarTicket(BaseModel):
    id: str
    number: int | None
    title: str
    status: str
    score: float
    resolution: str | None


class DraftSource(BaseModel):
    id: str
    number: int | None
    title: str


class DraftReply(BaseModel):
    draft: str
    model: str
    sources: list[DraftSource]
