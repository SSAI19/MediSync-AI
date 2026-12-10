"""Tests for the one-time first-Admin bootstrap (scripts/bootstrap_admin.py)."""

from pathlib import Path
import os
import sqlite3
import subprocess
import sys

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import create_engine, event, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import Settings, get_settings
from app.core.security import hash_password, verify_password
from app.db.admin_bootstrap import (
    ENV_EMAIL,
    ENV_FULL_NAME,
    ENV_PASSWORD,
    BootstrapConfigError,
    load_config,
    run,
)
from app.db.base import Base
from app.db.seed import seed_database
from app.models import User

BACKEND_ROOT = Path(__file__).resolve().parents[1]
STRONG_PASSWORD = "Unique-Bootstrap-Pass-2026!"  # test-only value
OTHER_PASSWORD = "A-Completely-Different-Secret-77"  # test-only value
EMAIL_MIXED_CASE = "Admin@Hospital.Example.org"
EMAIL = EMAIL_MIXED_CASE.lower()


def _env(**overrides: str) -> dict[str, str]:
    env = {ENV_EMAIL: EMAIL_MIXED_CASE, ENV_PASSWORD: STRONG_PASSWORD}
    env.update(overrides)
    return {k: v for k, v in env.items() if v is not None}


@pytest.fixture()
def factory(tmp_path):
    engine = create_engine(
        f"sqlite:///{(tmp_path / 'bootstrap.db').as_posix()}",
        connect_args={"check_same_thread": False},
        future=True,
    )

    @event.listens_for(engine, "connect")
    def _fk(dbapi_conn, _record):
        cursor = dbapi_conn.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    import app.models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    return sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def _users(factory) -> list[User]:
    with factory() as db:
        users = list(db.scalars(select(User).order_by(User.id)))
        db.expunge_all()
        return users


def _add_user(factory, *, email: str, role: str, password: str = "Existing-User-Pass-1!", active: bool = True) -> str:
    hashed = hash_password(password)
    with factory() as db:
        db.add(User(full_name="Existing", email=email, hashed_password=hashed, role=role, is_active=active))
        db.commit()
    return hashed


# --------------------------------------------------------------------------- creation


def test_creates_single_admin_with_project_hashing(factory, capsys):
    assert run(_env(), factory) == 0

    users = _users(factory)
    assert len(users) == 1
    admin = users[0]
    assert admin.email == EMAIL  # normalized: login lower-cases the submitted email
    assert admin.role == "Admin"
    assert admin.is_active is True
    assert admin.facility_id is None
    assert admin.full_name == "System Administrator"
    # Project's existing PBKDF2 scheme, verifiable with the project's own verifier.
    assert admin.hashed_password.startswith("pbkdf2_sha256$100000$")
    assert STRONG_PASSWORD not in admin.hashed_password
    assert verify_password(STRONG_PASSWORD, admin.hashed_password) is True
    assert verify_password(OTHER_PASSWORD, admin.hashed_password) is False
    assert "Created Admin account" in capsys.readouterr().out


def test_custom_full_name_is_used(factory):
    assert run(_env(**{ENV_FULL_NAME: "  Dr. Jane Doe  "}), factory) == 0
    assert _users(factory)[0].full_name == "Dr. Jane Doe"


# --------------------------------------------------------------------------- idempotency / safety


def test_rerun_is_noop_and_does_not_reset_password(factory):
    assert run(_env(), factory) == 0
    first = _users(factory)[0]

    # Repeated startup, even with a DIFFERENT password in the environment.
    assert run(_env(), factory) == 0
    assert run(_env(**{ENV_PASSWORD: OTHER_PASSWORD}), factory) == 0

    users = _users(factory)
    assert len(users) == 1
    assert users[0].id == first.id
    assert users[0].hashed_password == first.hashed_password  # byte-identical: never re-hashed
    assert verify_password(STRONG_PASSWORD, users[0].hashed_password) is True
    assert verify_password(OTHER_PASSWORD, users[0].hashed_password) is False


def test_does_not_create_second_admin_with_different_email(factory, capsys):
    assert run(_env(), factory) == 0
    assert run(_env(**{ENV_EMAIL: "someone.else@hospital.example.org"}), factory) == 0
    assert [u.email for u in _users(factory)] == [EMAIL]
    assert "already exists" in capsys.readouterr().out


def test_existing_non_admin_accounts_are_untouched(factory):
    fm_hash = _add_user(factory, email="fm@hospital.example.org", role="Facility Manager")
    im_hash = _add_user(factory, email="im@hospital.example.org", role="Inventory Manager", active=False)
    before = {u.email: (u.id, u.role, u.is_active, u.hashed_password, u.full_name) for u in _users(factory)}

    assert run(_env(), factory) == 0

    after = {u.email: (u.id, u.role, u.is_active, u.hashed_password, u.full_name) for u in _users(factory)}
    assert len(after) == 3
    for email in before:
        assert after[email] == before[email]
    assert after["fm@hospital.example.org"][3] == fm_hash
    assert after["im@hospital.example.org"][3] == im_hash
    assert after[EMAIL][1] == "Admin"


def test_refuses_to_promote_or_modify_non_admin_owning_the_email(factory, capsys):
    original_hash = _add_user(factory, email=EMAIL, role="Facility Manager")
    assert run(_env(), factory) == 1
    users = _users(factory)
    assert len(users) == 1
    assert users[0].role == "Facility Manager"  # not promoted
    assert users[0].hashed_password == original_hash  # not re-passworded
    err = capsys.readouterr().err
    assert "non-Admin" in err
    assert STRONG_PASSWORD not in err


def test_mixed_case_duplicate_of_existing_admin_is_not_recreated(factory):
    hashed = _add_user(factory, email=EMAIL_MIXED_CASE, role="Admin")  # stored mixed-case by hand
    assert run(_env(), factory) == 0
    users = _users(factory)
    assert len(users) == 1
    assert users[0].hashed_password == hashed


def test_inactive_admin_is_never_reactivated(factory, capsys):
    hashed = _add_user(factory, email=EMAIL, role="Admin", active=False)
    assert run(_env(), factory) == 0
    users = _users(factory)
    assert len(users) == 1
    assert users[0].is_active is False
    assert users[0].hashed_password == hashed
    assert "INACTIVE" in capsys.readouterr().out


def test_seeded_database_is_left_completely_untouched(factory, monkeypatch):
    """A realistic existing DB (demo data + demo users): bootstrap must change nothing."""
    monkeypatch.setenv("APP_ENV", "development")
    get_settings.cache_clear()
    try:
        with factory() as db:
            assert seed_database(db, demo_password="SyntheticTestOnly!2026") is True

        def snapshot():
            with factory() as db:
                counts = {
                    t.name: db.scalar(select(func.count()).select_from(t)) for t in Base.metadata.sorted_tables
                }
                hashes = dict(db.execute(select(User.email, User.hashed_password)).all())
            return counts, hashes

        before = snapshot()
        assert before[0]["users"] == 5  # includes the seeded admin
        assert run(_env(), factory) == 0  # an Admin already exists -> safe no-op
        assert snapshot() == before
    finally:
        get_settings.cache_clear()


def test_unconfigured_run_is_harmless_when_admin_exists_but_fails_when_not(factory, capsys):
    # Nothing configured and no admin: fail loudly, change nothing.
    assert run({}, factory) == 1
    assert _users(factory) == []
    assert "not set" in capsys.readouterr().err

    # Admin exists, vars removed but temporary start command left in place: must not crash the app.
    assert run(_env(), factory) == 0
    assert run({}, factory) == 0
    assert len(_users(factory)) == 1


def test_lost_insert_race_is_treated_as_already_exists(factory, monkeypatch):
    """If another instance inserts the same Admin between our check and our insert."""
    competitor_hash = hash_password(OTHER_PASSWORD)
    original_flush = Session.flush
    state = {"fired": False}

    def racing_flush(self, *args, **kwargs):
        if not state["fired"] and any(isinstance(o, User) for o in self.new):
            state["fired"] = True
            with factory() as other:
                other.add(
                    User(full_name="Racer", email=EMAIL, hashed_password=competitor_hash, role="Admin", is_active=True)
                )
                other.commit()
            raise IntegrityError("INSERT", {}, Exception("unique"))
        return original_flush(self, *args, **kwargs)

    monkeypatch.setattr(Session, "flush", racing_flush)
    assert run(_env(), factory) == 0
    users = _users(factory)
    assert len(users) == 1
    assert users[0].hashed_password == competitor_hash  # the racer's account was not overwritten


# --------------------------------------------------------------------------- invalid configuration fails safely


@pytest.mark.parametrize(
    "overrides, expected",
    [
        ({ENV_EMAIL: None}, "BOOTSTRAP_ADMIN_EMAIL is not set"),
        ({ENV_PASSWORD: None}, "BOOTSTRAP_ADMIN_PASSWORD is not set"),
        ({ENV_EMAIL: "not-an-email"}, "valid email"),
        ({ENV_EMAIL: "a@b"}, "valid email"),
        ({ENV_EMAIL: "has space@x.org"}, "valid email"),
        ({ENV_PASSWORD: "Short1!"}, "12-128 characters"),
        ({ENV_PASSWORD: "x" * 129}, "12-128 characters"),
        ({ENV_PASSWORD: " " + STRONG_PASSWORD}, "whitespace"),
        ({ENV_PASSWORD: STRONG_PASSWORD + "\n"}, "whitespace"),
        ({ENV_PASSWORD: "please-change_me-now-123"}, "unique"),
        ({ENV_PASSWORD: EMAIL}, "unique"),
        ({ENV_FULL_NAME: "N" * 121}, "at most 120"),
    ],
)
def test_invalid_configuration_creates_nothing_and_leaks_nothing(factory, capsys, overrides, expected):
    assert run(_env(**overrides), factory) == 1
    assert _users(factory) == []
    captured = capsys.readouterr()
    assert expected in captured.err
    assert STRONG_PASSWORD not in captured.out + captured.err


def test_config_repr_never_contains_password():
    config = load_config(_env())
    assert STRONG_PASSWORD not in repr(config)
    with pytest.raises(BootstrapConfigError):
        load_config({})


# --------------------------------------------------------------------------- no secrets in logs, even on errors


def test_success_output_contains_no_secrets(factory, capsys):
    assert run(_env(), factory) == 0
    stored = _users(factory)[0].hashed_password
    captured = capsys.readouterr()
    combined = captured.out + captured.err
    assert STRONG_PASSWORD not in combined
    assert stored not in combined
    assert stored.split("$")[-1] not in combined  # the raw digest


def test_database_errors_print_only_the_exception_class(capsys):
    def broken_factory():
        raise RuntimeError("postgresql://user:SUPERSECRETDBPASS@host/db connection failed")

    assert run(_env(), broken_factory) == 1
    captured = capsys.readouterr()
    assert "RuntimeError" in captured.err
    assert "SUPERSECRETDBPASS" not in captured.out + captured.err
    assert STRONG_PASSWORD not in captured.out + captured.err


def test_insert_failure_does_not_leak_sql_parameters(factory, monkeypatch, capsys):
    def failing_flush(self, *args, **kwargs):
        raise IntegrityError("INSERT INTO users ...", {"hashed_password": "LEAKME-HASH", "email": EMAIL}, Exception("x"))

    monkeypatch.setattr(Session, "flush", failing_flush)
    assert run(_env(), factory) == 1
    captured = capsys.readouterr()
    assert "LEAKME-HASH" not in captured.out + captured.err
    assert STRONG_PASSWORD not in captured.out + captured.err
    assert _users(factory) == []


# --------------------------------------------------------------------------- login through the real API


@pytest.fixture()
def api_client(factory):
    from app.api.routes.auth import reset_login_rate_limits
    from app.db.session import get_db
    from app.main import create_application

    get_settings.cache_clear()
    reset_login_rate_limits()
    app = create_application()

    def override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    yield TestClient(app)  # no `with`: skip lifespan so the test never touches the default DB file
    reset_login_rate_limits()
    get_settings.cache_clear()


def test_bootstrapped_admin_can_log_in_and_bad_credentials_still_fail(factory, api_client):
    assert run(_env(), factory) == 0

    ok = api_client.post("/api/auth/login", json={"email": EMAIL, "password": STRONG_PASSWORD})
    assert ok.status_code == 200
    body = ok.json()
    assert body["user"]["role"] == "Admin"
    assert body["user"]["email"] == EMAIL
    assert body["token_type"] == "bearer"
    me = api_client.get("/api/auth/me", headers={"Authorization": f"Bearer {body['access_token']}"})
    assert me.status_code == 200 and me.json()["role"] == "Admin"

    # The browser/user may type the email in any case or with stray spaces: login normalizes it.
    mixed = api_client.post("/api/auth/login", json={"email": f"  {EMAIL_MIXED_CASE} ", "password": STRONG_PASSWORD})
    assert mixed.status_code == 200

    wrong_pw = api_client.post("/api/auth/login", json={"email": EMAIL, "password": OTHER_PASSWORD})
    assert wrong_pw.status_code == 401
    assert wrong_pw.json()["error"]["message"] == "Invalid email or password."
    wrong_email = api_client.post("/api/auth/login", json={"email": "nobody@hospital.example.org", "password": STRONG_PASSWORD})
    assert wrong_email.status_code == 401


def test_login_fails_before_bootstrap_which_is_the_reported_symptom(factory, api_client):
    """Empty users table (what production start produces) -> exactly the reported error."""
    resp = api_client.post("/api/auth/login", json={"email": EMAIL, "password": STRONG_PASSWORD})
    assert resp.status_code == 401
    assert resp.json()["error"]["message"] == "Invalid email or password."


# --------------------------------------------------------------------------- production security untouched


def test_production_security_settings_are_unchanged():
    with pytest.raises(ValueError, match="seeding must be disabled"):
        Settings(_env_file=None, app_env="production", secret_key="x" * 40, seed_on_startup=True)
    with pytest.raises(ValueError, match="at least 32 characters"):
        Settings(_env_file=None, app_env="production", secret_key="short")
    with pytest.raises(ValueError, match="Wildcard CORS"):
        Settings(_env_file=None, app_env="production", secret_key="x" * 40, cors_origins="*")
    # Bootstrap credentials are deliberately NOT part of the cached application settings.
    cfg = Settings(_env_file=None, app_env="production", secret_key="x" * 40)
    assert not any("bootstrap" in name for name in type(cfg).model_fields)


def test_no_public_admin_creation_endpoint_was_added():
    from app.main import create_application

    paths = set(create_application().openapi()["paths"])
    assert not any(word in path.lower() for path in paths for word in ("bootstrap", "register", "signup", "setup"))
    assert {p for p in paths if p.startswith("/api/auth")} == {"/api/auth/login", "/api/auth/me"}


# --------------------------------------------------------------------------- real scripts, production mode


def _script_env(db_file: Path, **extra: str) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith(("BOOTSTRAP_ADMIN", "DATABASE_URL", "APP_ENV"))}
    env.update(
        APP_ENV="production",
        SECRET_KEY="k" * 48,
        SEED_ON_STARTUP="false",
        CORS_ORIGINS='["https://medisync-frontend.onrender.com"]',
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
    )
    env.update(extra)
    return env


def _run_script(name: str, env: dict[str, str], cwd: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(BACKEND_ROOT / "scripts" / name)],
        env=env,
        cwd=cwd,  # a directory with no .env so the developer's local .env can't interfere
        capture_output=True,
        text=True,
        timeout=120,
    )


def test_scripts_in_production_mode_like_the_render_start_command(tmp_path):
    db_file = tmp_path / "prod.db"
    env = _script_env(db_file, **{ENV_EMAIL: EMAIL_MIXED_CASE, ENV_PASSWORD: STRONG_PASSWORD})

    assert _run_script("init_db.py", env, tmp_path).returncode == 0
    first = _run_script("bootstrap_admin.py", env, tmp_path)
    assert first.returncode == 0, first.stderr
    assert "Created Admin account" in first.stdout

    def stored():
        with sqlite3.connect(db_file) as conn:
            return conn.execute("SELECT email, role, is_active, hashed_password FROM users").fetchall()

    rows = stored()
    assert len(rows) == 1 and rows[0][:3] == (EMAIL, "Admin", 1)
    assert verify_password(STRONG_PASSWORD, rows[0][3])

    # Second boot (restart) and a boot with a different password env: still the same single row.
    second = _run_script("bootstrap_admin.py", env, tmp_path)
    changed = _run_script("bootstrap_admin.py", _script_env(db_file, **{ENV_EMAIL: EMAIL, ENV_PASSWORD: OTHER_PASSWORD}), tmp_path)
    assert second.returncode == 0 and changed.returncode == 0
    assert stored() == rows

    # Env vars removed but the temporary start command left behind: harmless no-op.
    removed = _run_script("bootstrap_admin.py", _script_env(db_file), tmp_path)
    assert removed.returncode == 0 and stored() == rows

    for proc in (first, second, changed, removed):
        assert STRONG_PASSWORD not in proc.stdout + proc.stderr
        assert OTHER_PASSWORD not in proc.stdout + proc.stderr
        assert rows[0][3] not in proc.stdout + proc.stderr


def test_script_fails_safely_on_invalid_production_config_without_echoing_settings(tmp_path):
    db_file = tmp_path / "bad.db"
    secret_db_url = f"sqlite:///{db_file.as_posix()}"
    env = _script_env(db_file, SECRET_KEY="too-short", **{ENV_EMAIL: EMAIL, ENV_PASSWORD: STRONG_PASSWORD})
    proc = _run_script("bootstrap_admin.py", env, tmp_path)
    assert proc.returncode == 1
    assert "Could not load application configuration" in proc.stderr
    combined = proc.stdout + proc.stderr
    assert STRONG_PASSWORD not in combined
    assert "too-short" not in combined
    assert secret_db_url not in combined
    assert not db_file.exists()  # nothing was created
