"""CLI wrapper for generating the Tamil Nadu synthetic healthcare dataset."""

from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.db.seed import seed_database  # noqa: E402
from app.db.session import SessionLocal, init_db  # noqa: E402


def generate_synthetic_data() -> bool:
    """Ensure tables exist and populate synthetic dataset if empty."""
    init_db()
    with SessionLocal() as db:
        return seed_database(db)


if __name__ == "__main__":
    seeded = generate_synthetic_data()
    if seeded:
        print("Synthetic Tamil Nadu healthcare dataset generated successfully.")
    else:
        print("Database already contains records; skipped synthetic data generation.")
