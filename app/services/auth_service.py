import asyncio
import secrets
from datetime import UTC, datetime

from bson import ObjectId
from pymongo import ReturnDocument
from pymongo.errors import DuplicateKeyError

from app.config import settings
from app.models.database import get_database
from app.models.user import UserCreate, UserInDB, UserRole
from app.utils.security import get_password_hash, verify_password

# Checked when the email is unknown, so the response time does not reveal which emails have accounts.
_NO_ACCOUNT_HASH = get_password_hash(secrets.token_urlsafe())


class DuplicateUser(Exception):
    pass


class AuthService:
    async def create_user(self, data: UserCreate, role: UserRole = UserRole.USER) -> UserInDB:
        # The unique index settles races. It cannot see an old row stored in mixed case, so look for that first.
        if await self.get_user_by_email(data.email):
            raise DuplicateUser("Email already registered")
        user = {
            "email": data.email.lower(),
            "username": data.username,
            "hashed_password": await asyncio.to_thread(get_password_hash, data.password),
            "full_name": data.full_name,
            "role": role,
            "skills": [],
            "is_active": True,
            "created_at": datetime.now(UTC),
            "updated_at": None,
        }
        if settings.demo_mode:
            user["demo"] = True
        try:
            await get_database().users.insert_one(user)
        except DuplicateKeyError as exc:
            taken = "Email already registered" if "email" in exc.details["keyPattern"] else "Username already taken"
            raise DuplicateUser(taken) from exc
        return UserInDB(**user)

    async def authenticate_user(self, email: str, password: str) -> UserInDB | None:
        user = await self.get_user_by_email(email)
        hashed = user.hashed_password if user else _NO_ACCOUNT_HASH
        matches = await asyncio.to_thread(verify_password, password, hashed)
        return user if matches else None

    async def get_user_by_email(self, email: str) -> UserInDB | None:
        # Emails are stored lowercase now, but old rows kept the case they were typed in.
        doc = await get_database().users.find_one({"email": {"$in": [email, email.lower()]}})
        return UserInDB(**doc) if doc else None

    async def get_user_by_id(self, user_id: str) -> UserInDB | None:
        if not ObjectId.is_valid(user_id):
            return None
        doc = await get_database().users.find_one({"_id": ObjectId(user_id)})
        return UserInDB(**doc) if doc else None

    async def update_user(self, user_id: ObjectId, changes: dict) -> UserInDB | None:
        doc = await get_database().users.find_one_and_update(
            {"_id": user_id},
            {"$set": {**changes, "updated_at": datetime.now(UTC)}},
            return_document=ReturnDocument.AFTER,
        )
        return UserInDB(**doc) if doc else None

    async def set_password(self, user: UserInDB, password: str) -> UserInDB | None:
        """None when the password changed since `user` was read, so two requests cannot use one reset link."""
        doc = await get_database().users.find_one_and_update(
            {"_id": user.id, "hashed_password": user.hashed_password},
            {
                "$set": {
                    "hashed_password": await asyncio.to_thread(get_password_hash, password),
                    # Whole seconds, like the login time in a token: sessions from before this moment end.
                    "password_changed_at": datetime.now(UTC).replace(microsecond=0),
                }
            },
            return_document=ReturnDocument.AFTER,
        )
        return UserInDB(**doc) if doc else None

    async def get_all_users(self) -> list[UserInDB]:
        return [UserInDB(**doc) async for doc in get_database().users.find().sort("created_at", 1)]


auth_service = AuthService()
