"""Authentication and role-based access control (RBAC) FastAPI dependencies."""

from fastapi import Depends, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import AppError
from app.core.security import decode_access_token
from app.db.session import get_db
from app.models import User

bearer_scheme = HTTPBearer(auto_error=False)


class UnauthorizedError(AppError):
    """Raised when authentication credentials are missing or invalid."""

    def __init__(self, message: str = "Authentication required.") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_401_UNAUTHORIZED,
            code="UNAUTHORIZED",
        )


class ForbiddenError(AppError):
    """Raised when an authenticated user lacks required role or facility permissions."""

    def __init__(self, message: str = "Insufficient permissions for this action.") -> None:
        super().__init__(
            message=message,
            status_code=status.HTTP_403_FORBIDDEN,
            code="FORBIDDEN",
        )


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> User:
    """Resolve and validate the currently authenticated active user from Bearer JWT."""
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("Missing Bearer authentication token.")

    settings = get_settings()
    try:
        payload = decode_access_token(credentials.credentials, settings.secret_key)
        user_id = int(payload["sub"])
    except (ValueError, KeyError, TypeError) as exc:
        raise UnauthorizedError("Invalid or expired authentication token.") from exc

    user = db.get(User, user_id)
    if user is None or not user.is_active:
        raise UnauthorizedError("User account is inactive or no longer exists.")
    return user


def require_roles(*allowed_roles: str):
    """Return a FastAPI dependency enforcing role membership."""

    def _dependency(current_user: User = Depends(get_current_user)) -> User:
        if current_user.role not in allowed_roles:
            raise ForbiddenError(
                f"Role '{current_user.role}' is not permitted to perform this operation."
            )
        return current_user

    return _dependency


def assert_facility_access(current_user: User, facility_id: int) -> None:
    """Ensure non-admin users can only access or mutate records within their assigned facility."""
    if current_user.role == "Admin":
        return
    if current_user.facility_id is None or current_user.facility_id != facility_id:
        raise ForbiddenError(
            f"User is not authorized to access resources for facility ID {facility_id}."
        )


def resolve_facility_scope(current_user: User, requested_facility_id: int | None) -> int | None:
    """Resolve effective facility_id filter enforcing facility-level RBAC for non-Admin users."""
    if current_user.role == "Admin":
        return requested_facility_id
    if current_user.facility_id is None:
        raise ForbiddenError("User account is not assigned to a healthcare facility.")
    if requested_facility_id is not None and requested_facility_id != current_user.facility_id:
        raise ForbiddenError(
            f"User is not authorized to access resources for facility ID {requested_facility_id}."
        )
    return current_user.facility_id
