from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated

from bson import ObjectId
from pydantic import BaseModel, BeforeValidator, ConfigDict, EmailStr, Field, StringConstraints

# min_length matters: an empty skill would match every ticket during assignment.
Skill = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]


class UserRole(StrEnum):
    USER = "user"
    MODERATOR = "moderator"
    ADMIN = "admin"


class UserInDB(BaseModel):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    id: ObjectId = Field(alias="_id")
    email: str
    username: str
    hashed_password: str
    full_name: str | None = None
    role: UserRole = UserRole.USER
    skills: list[str] = []
    is_active: bool = True
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime | None = None
    password_changed_at: datetime | None = None
    demo: bool = False


Password = Annotated[str, StringConstraints(min_length=8, max_length=128)]


class UserCreate(BaseModel):
    email: EmailStr
    username: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=50)]
    password: Password
    full_name: str | None = Field(None, max_length=100)


class UserLogin(BaseModel):
    email: EmailStr
    password: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: Password


class PasswordForgotten(BaseModel):
    email: EmailStr


class PasswordReset(BaseModel):
    token: str
    new_password: Password


class DemoLogin(BaseModel):
    role: UserRole


class UserUpdate(BaseModel):
    role: UserRole | None = None
    skills: list[Skill] | None = Field(None, max_length=50)
    is_active: bool | None = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: Annotated[str, BeforeValidator(str)]
    email: str
    username: str
    full_name: str | None
    role: UserRole
    skills: list[str]
    is_active: bool
    created_at: datetime


class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserResponse
