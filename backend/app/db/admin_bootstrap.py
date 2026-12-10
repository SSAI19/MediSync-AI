"""One-time, idempotent bootstrap of the first Admin account.

Intended for hosts without Shell access (e.g. Render free plan). It is run from the service
start command via ``scripts/bootstrap_admin.py`` and is *not* reachable over HTTP.

Guarantees:
- Creates at most ONE ``Admin`` user, and only when no Admin exists yet.
- Never modifies, promotes, reactivates, or re-passwords any existing user.
- Uses the project's own ``hash_password`` / ``verify_password`` (PBKDF2-HMAC-SHA256).
- Reads credentials from process environment variables only; never writes them anywhere
  except the password *hash* in the ``users`` table, and never prints passwords, hashes,
  connection strings, or SQL parameters.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
import re
import sys

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.models import User

ENV_EMAIL = "BOOTSTRAP_ADMIN_EMAIL"
ENV_PASSWORD = "BOOTSTRAP_ADMIN_PASSWORD"
ENV_FULL_NAME = "BOOTSTRAP_ADMIN_FULL_NAME"

ADMIN_ROLE = "Admin"
DEFAULT_FULL_NAME = "System Administrator"

# Limits mirror the existing schema so the account can actually sign in:
# LoginRequest allows email 5-150 chars and password up to 128 chars; users.full_name is 120.
MIN_EMAIL_LENGTH = 5
MAX_EMAIL_LENGTH = 150
MIN_PASSWORD_LENGTH = 12  # same floor the project already enforces for DEMO_USER_PASSWORD
MAX_PASSWORD_LENGTH = 128
MAX_FULL_NAME_LENGTH = 120

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_PLACEHOLDER_TOKENS = ("change_me", "changeme", "placeholder", "password123", "demo!2026")

OUTCOME_CREATED = "created"
OUTCOME_EXISTS = "exists"
OUTCOME_ADMIN_PRESENT = "admin_present"


class BootstrapConfigError(ValueError):
    """Bootstrap environment variables are missing or invalid. Messages never contain secrets."""


class BootstrapConflictError(RuntimeError):
    """The requested email belongs to a non-Admin account; it is never modified or promoted."""


class BootstrapError(RuntimeError):
    """The Admin could not be created safely. Messages never contain secrets."""


@dataclass(frozen=True)
class BootstrapConfig:
    email: str
    password: str = field(repr=False)  # repr=False: never leak via accidental logging
    full_name: str


@dataclass(frozen=True)
class BootstrapResult:
    outcome: str
    user_id: int | None
    email: str | None
    is_active: bool | None = None


def load_config(environ: Mapping[str, str]) -> BootstrapConfig:
    """Validate bootstrap environment variables. Raises BootstrapConfigError (no secrets in text)."""
    raw_email = (environ.get(ENV_EMAIL) or "").strip()
    if not raw_email:
        raise BootstrapConfigError(f"{ENV_EMAIL} is not set.")
    email = raw_email.lower()  # login lower-cases the submitted email, so it must be stored lower-cased
    if not (MIN_EMAIL_LENGTH <= len(email) <= MAX_EMAIL_LENGTH) or not _EMAIL_PATTERN.match(email):
        raise BootstrapConfigError(
            f"{ENV_EMAIL} must be a valid email address ({MIN_EMAIL_LENGTH}-{MAX_EMAIL_LENGTH} characters)."
        )

    password = environ.get(ENV_PASSWORD)
    if password is None or password == "":
        raise BootstrapConfigError(f"{ENV_PASSWORD} is not set.")
    if password != password.strip():
        raise BootstrapConfigError(
            f"{ENV_PASSWORD} has leading or trailing whitespace (check for a pasted space or newline)."
        )
    if not (MIN_PASSWORD_LENGTH <= len(password) <= MAX_PASSWORD_LENGTH):
        raise BootstrapConfigError(
            f"{ENV_PASSWORD} must be {MIN_PASSWORD_LENGTH}-{MAX_PASSWORD_LENGTH} characters "
            f"(the login form rejects passwords longer than {MAX_PASSWORD_LENGTH})."
        )
    lowered = password.lower()
    if lowered == email or any(token in lowered for token in _PLACEHOLDER_TOKENS):
        raise BootstrapConfigError(
            f"{ENV_PASSWORD} must be unique: not a placeholder, and not the same as the email."
        )

    full_name = (environ.get(ENV_FULL_NAME) or "").strip() or DEFAULT_FULL_NAME
    if len(full_name) > MAX_FULL_NAME_LENGTH:
        raise BootstrapConfigError(f"{ENV_FULL_NAME} must be at most {MAX_FULL_NAME_LENGTH} characters.")

    return BootstrapConfig(email=email, password=password, full_name=full_name)


def _first_admin(db: Session) -> User | None:
    return db.scalar(select(User).where(User.role == ADMIN_ROLE).order_by(User.id).limit(1))


def _find_existing(db: Session, email: str) -> BootstrapResult | None:
    """Return a no-op result if the target email or any Admin already exists, else None."""
    # func.lower guards against a manually inserted mixed-case duplicate of the same address.
    by_email = db.scalar(select(User).where(func.lower(User.email) == email))
    if by_email is not None:
        if by_email.role != ADMIN_ROLE:
            raise BootstrapConflictError(
                f"{email} already belongs to a non-Admin account. It was not modified or promoted. "
                f"Use a different {ENV_EMAIL}."
            )
        return BootstrapResult(OUTCOME_EXISTS, by_email.id, by_email.email, by_email.is_active)

    admin = _first_admin(db)
    if admin is not None:
        return BootstrapResult(OUTCOME_ADMIN_PRESENT, admin.id, admin.email, admin.is_active)
    return None


def bootstrap_admin(db: Session, config: BootstrapConfig) -> BootstrapResult:
    """Create the first Admin if (and only if) none exists. Commits on success, else rolls back."""
    existing = _find_existing(db, config.email)
    if existing is not None:
        return existing

    hashed = hash_password(config.password)
    if not verify_password(config.password, hashed):
        raise BootstrapError("Password hashing self-check failed; nothing was created.")

    user = User(
        full_name=config.full_name,
        email=config.email,
        hashed_password=hashed,
        role=ADMIN_ROLE,
        facility_id=None,
        is_active=True,
    )
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        # Another instance may have created it between our check and insert. Re-evaluate once.
        db.rollback()
        existing = _find_existing(db, config.email)
        if existing is not None:
            return existing
        raise BootstrapError("Database rejected the new Admin account; nothing was created.") from None

    # Prove the stored hash verifies the intended password before committing.
    stored_hash = db.scalar(select(User.hashed_password).where(User.id == user.id))
    if stored_hash is None or not verify_password(config.password, stored_hash):
        db.rollback()
        raise BootstrapError("Stored password hash failed verification; nothing was created.")

    db.commit()
    return BootstrapResult(OUTCOME_CREATED, user.id, user.email, True)


def _log(message: str) -> None:
    print(f"[bootstrap-admin] {message}", flush=True)


def _err(message: str) -> None:
    print(f"[bootstrap-admin] {message}", file=sys.stderr, flush=True)


def run(environ: Mapping[str, str], session_factory: Callable[[], Session]) -> int:
    """CLI driver. Returns a process exit code: 0 = done or safe no-op, 1 = failed (nothing changed).

    Only exception *class names* are ever printed: SQLAlchemy messages can embed bound SQL
    parameters (email, password hash) and connection details.
    """
    try:
        with session_factory() as db:
            if not any((environ.get(name) or "").strip() for name in (ENV_EMAIL, ENV_PASSWORD)):
                # Not configured. Harmless if an Admin already exists (e.g. the temporary start
                # command was left in place after the variables were removed).
                admin = _first_admin(db)
                if admin is not None:
                    _log(
                        f"{ENV_EMAIL}/{ENV_PASSWORD} are not set and an Admin account already exists "
                        f"({admin.email}). Nothing to do."
                    )
                    return 0
                _err(
                    f"No Admin account exists and {ENV_EMAIL}/{ENV_PASSWORD} are not set. "
                    "Set them, then redeploy. No changes were made."
                )
                return 1

            try:
                config = load_config(environ)
            except BootstrapConfigError as exc:
                _err(f"Configuration error: {exc} No changes were made.")
                return 1

            result = bootstrap_admin(db, config)
    except BootstrapConflictError as exc:
        _err(f"Refused: {exc}")
        return 1
    except BootstrapError as exc:
        _err(f"Failed: {exc}")
        return 1
    except Exception as exc:  # noqa: BLE001 - deliberately generic: see docstring
        _err(
            f"Unexpected error ({type(exc).__name__}); no changes were committed. "
            "Check DATABASE_URL and that scripts/init_db.py ran first."
        )
        return 1

    if result.outcome == OUTCOME_CREATED:
        _log(
            f"Created Admin account {result.email} (id={result.user_id}). "
            f"Now delete {ENV_PASSWORD} from the environment and restore the normal start command."
        )
    elif result.outcome == OUTCOME_EXISTS:
        state = "active" if result.is_active else "INACTIVE (this script never reactivates accounts)"
        _log(f"Admin account {result.email} already exists ({state}). Nothing changed; password untouched.")
    else:
        state = "active" if result.is_active else "INACTIVE (this script never reactivates accounts)"
        _log(
            f"An Admin account already exists ({result.email}, {state}). "
            "No account was created and nothing changed."
        )
    return 0
