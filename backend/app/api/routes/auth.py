"""Authentication endpoints for login and session profile verification."""

from collections import defaultdict, deque
import threading
import time

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import UnauthorizedError, get_current_user
from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.security import create_access_token, verify_password
from app.db.session import get_db
from app.models import User
from app.schemas.auth import LoginRequest, TokenResponse, UserProfile

router = APIRouter(prefix="/auth", tags=["Authentication"])

_LOGIN_ATTEMPTS: dict[tuple[str, str], deque[float]] = defaultdict(deque)
_LOGIN_ATTEMPTS_LOCK = threading.Lock()
_LAST_LOGIN_BUCKET_CLEANUP = 0.0
_LOGIN_WINDOW_SECONDS = 60.0


def reset_login_rate_limits() -> None:
    """Clear in-memory login throttling state for isolated tests."""
    global _LAST_LOGIN_BUCKET_CLEANUP
    with _LOGIN_ATTEMPTS_LOCK:
        _LOGIN_ATTEMPTS.clear()
        _LAST_LOGIN_BUCKET_CLEANUP = 0.0


def _prune_login_buckets(now: float) -> None:
    global _LAST_LOGIN_BUCKET_CLEANUP
    if now - _LAST_LOGIN_BUCKET_CLEANUP < _LOGIN_WINDOW_SECONDS:
        return
    for key, bucket in list(_LOGIN_ATTEMPTS.items()):
        while bucket and now - bucket[0] >= _LOGIN_WINDOW_SECONDS:
            bucket.popleft()
        if not bucket:
            del _LOGIN_ATTEMPTS[key]
    _LAST_LOGIN_BUCKET_CLEANUP = now


def _enforce_login_rate_limit(request: Request, normalized_email: str) -> None:
    """Reject accounts or remote IPs with too many recent failed login attempts."""
    settings = get_settings()
    now = time.monotonic()
    remote_ip = request.client.host if request.client is not None else "unknown"
    email_key = ("email", normalized_email)
    ip_key = ("ip", remote_ip)

    with _LOGIN_ATTEMPTS_LOCK:
        _prune_login_buckets(now)
        email_bucket = _LOGIN_ATTEMPTS.get(email_key, ())
        ip_bucket = _LOGIN_ATTEMPTS.get(ip_key, ())

        if (
            len(email_bucket) >= max(1, settings.login_rate_limit_per_minute)
            or len(ip_bucket) >= max(1, settings.login_ip_rate_limit_per_minute)
        ):
            raise AppError(
                message="Too many sign-in attempts. Please wait a minute and try again.",
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                code="LOGIN_RATE_LIMITED",
            )


def _record_login_failure(request: Request, normalized_email: str) -> None:
    """Record a failed login against both the normalized account and remote IP."""
    now = time.monotonic()
    remote_ip = request.client.host if request.client is not None else "unknown"
    with _LOGIN_ATTEMPTS_LOCK:
        _prune_login_buckets(now)
        _LOGIN_ATTEMPTS[("email", normalized_email)].append(now)
        _LOGIN_ATTEMPTS[("ip", remote_ip)].append(now)


@router.post("/login", response_model=TokenResponse)
def login(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> TokenResponse:
    """Authenticate a user with email and password and issue a signed Bearer JWT."""
    normalized_email = payload.email.strip().lower()
    _enforce_login_rate_limit(request, normalized_email)
    user = db.scalar(select(User).where(User.email == normalized_email))
    if (
        user is None
        or not user.is_active
        or not verify_password(payload.password, user.hashed_password)
    ):
        _record_login_failure(request, normalized_email)
        raise UnauthorizedError("Invalid email or password.")

    settings = get_settings()
    token = create_access_token(
        subject=str(user.id),
        role=user.role,
        facility_id=user.facility_id,
        secret_key=settings.secret_key,
        expires_minutes=settings.access_token_expire_minutes,
    )
    return TokenResponse(
        access_token=token,
        token_type="bearer",
        expires_in=settings.access_token_expire_minutes * 60,
        user=UserProfile.model_validate(user),
    )


@router.get("/me", response_model=UserProfile)
def get_me(current_user: User = Depends(get_current_user)) -> UserProfile:
    """Return the authenticated user's profile."""
    return UserProfile.model_validate(current_user)
