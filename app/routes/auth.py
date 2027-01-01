import asyncio
from typing import Annotated

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.config import settings
from app.models.user import (
    DemoLogin,
    PasswordChange,
    PasswordForgotten,
    PasswordReset,
    Token,
    UserCreate,
    UserInDB,
    UserLogin,
    UserResponse,
    UserRole,
)
from app.services import email_service
from app.services.auth_service import DuplicateUser, auth_service
from app.utils.rate_limit import RateLimiter
from app.utils.security import (
    create_access_token,
    create_reset_token,
    reset_token_is_valid,
    reset_token_user,
    verify_password,
    verify_token,
)

router = APIRouter(prefix="/auth", tags=["Authentication"])
security = HTTPBearer()
login_attempts = RateLimiter(limit=5, window=300)
reset_requests = RateLimiter(limit=3, window=3600)

DEMO_EMAILS = {
    UserRole.USER: "customer@demo.example.com",
    UserRole.MODERATOR: "agent@demo.example.com",
    UserRole.ADMIN: "admin@demo.example.com",
}


async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)) -> UserInDB:
    session = verify_token(credentials.credentials)
    user = await auth_service.get_user_by_id(session[0]) if session else None
    outdated = user and user.password_changed_at and session[1] < user.password_changed_at
    if user is None or not user.is_active or outdated:
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Invalid or expired session, please log in again",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def _issue_token(user: UserInDB) -> Token:
    return Token(access_token=create_access_token(str(user.id)), user=UserResponse.model_validate(user))


@router.post("/signup", status_code=status.HTTP_201_CREATED)
async def signup(data: UserCreate) -> Token:
    try:
        return _issue_token(await auth_service.create_user(data))
    except DuplicateUser as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc)) from exc


@router.post("/login")
async def login(data: UserLogin) -> Token:
    # Counted before the password check, so parallel guesses cannot slip past the limit.
    key = data.email.lower()
    if not login_attempts.allow(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed logins, try again in 5 minutes")
    user = await auth_service.authenticate_user(data.email, data.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    login_attempts.reset(key)
    if not user.is_active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This account is deactivated")
    return _issue_token(user)


@router.post("/demo")
async def demo_login(data: DemoLogin) -> Token:
    user = await auth_service.get_user_by_email(DEMO_EMAILS[data.role]) if settings.demo_mode else None
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Demo login is not available")
    return _issue_token(user)


@router.post("/change-password")
async def change_password(data: PasswordChange, user: Annotated[UserInDB, Depends(get_current_user)]) -> Token:
    """Ends every other session of this user and returns a new one."""
    if settings.demo_mode:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Passwords cannot be changed in the demo")
    key = f"change {user.id}"
    if not login_attempts.allow(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many wrong passwords, try again in 5 minutes")
    if not await asyncio.to_thread(verify_password, data.current_password, user.hashed_password):
        # Not 401: the web app reads that as an expired session.
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "The current password is wrong")
    login_attempts.reset(key)
    changed = await auth_service.set_password(user, data.new_password)
    if changed is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "The password was changed somewhere else. Log in again.")
    return _issue_token(changed)


@router.post("/forgot-password", status_code=status.HTTP_202_ACCEPTED)
async def forgot_password(data: PasswordForgotten, background: BackgroundTasks) -> dict:
    """The same answer for every address, so nobody can find out who has an account."""
    if email_service.enabled() and reset_requests.allow(data.email.lower()):
        user = await auth_service.get_user_by_email(data.email)
        if user and user.is_active:
            token = create_reset_token(str(user.id), user.hashed_password)
            background.add_task(email_service.send_password_reset, user.email, token)
    return {"detail": "If this address has an account, a link to choose a new password is on its way."}


@router.post("/reset-password")
async def reset_password(data: PasswordReset) -> Token:
    user_id = reset_token_user(data.token)
    user = await auth_service.get_user_by_id(user_id) if user_id else None
    if user and user.is_active and reset_token_is_valid(data.token, user.hashed_password):
        changed = await auth_service.set_password(user, data.new_password)
        if changed:
            login_attempts.reset(user.email.lower())
            return _issue_token(changed)
    raise HTTPException(status.HTTP_400_BAD_REQUEST, "This link has expired or was already used. Ask for a new one.")


@router.get("/me", response_model=UserResponse)
async def me(current_user: UserInDB = Depends(get_current_user)):
    return current_user
