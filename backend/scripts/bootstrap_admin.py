"""One-time first-Admin bootstrap for hosts without Shell access (e.g. Render free plan).

Run it from the service start command, AFTER scripts/init_db.py:

    python scripts/init_db.py && python scripts/bootstrap_admin.py && uvicorn app.main:app ...

Environment variables (process environment only; this script does not read .env files):
    BOOTSTRAP_ADMIN_EMAIL      required, e.g. admin@yourdomain.org
    BOOTSTRAP_ADMIN_PASSWORD   required, 12-128 chars, no leading/trailing whitespace
    BOOTSTRAP_ADMIN_FULL_NAME  optional, defaults to "System Administrator"

Behaviour: creates ONE Admin only if no Admin exists. Never overwrites a password, never
promotes or reactivates an existing user, never seeds demo data. Exit code 0 on success or
a safe no-op; 1 on invalid configuration or any failure (nothing is committed).
After the account exists, remove BOOTSTRAP_ADMIN_PASSWORD and restore the normal start command.
"""

from pathlib import Path
import os
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))


def main() -> int:
    try:
        # Importing the session module validates production settings and builds the engine.
        # Catch broadly and print only the class name: validation errors can echo raw settings.
        from app.db.admin_bootstrap import run
        from app.db.session import SessionLocal
    except Exception as exc:  # noqa: BLE001
        print(
            "[bootstrap-admin] Could not load application configuration or database engine "
            f"({type(exc).__name__}). Check APP_ENV, SECRET_KEY and DATABASE_URL. No changes were made.",
            file=sys.stderr,
            flush=True,
        )
        return 1
    return run(os.environ, SessionLocal)


if __name__ == "__main__":
    sys.exit(main())
