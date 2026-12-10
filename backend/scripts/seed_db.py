"""Idempotent database seed script safe to run repeatedly."""

import argparse
from pathlib import Path
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from sqlalchemy import func, select  # noqa: E402

from app.db.seed import seed_database  # noqa: E402
from app.db.session import SessionLocal, init_db  # noqa: E402
from app.models import (  # noqa: E402
    ColdChainReading,
    ConsumptionRecord,
    Facility,
    IncomingShipment,
    InventoryBatch,
    Medicine,
    Notification,
    TransferProposal,
)


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Initialize schema and idempotently seed synthetic MediSync AI demo data."
    )
    parser.add_argument(
        "--allow-production-demo-seed",
        action="store_true",
        help=(
            "Explicitly permit manual seeding of synthetic demo data when APP_ENV=production. "
            "Requires DEMO_USER_PASSWORD to be set to a strong non-placeholder password."
        ),
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> None:
    args = parse_args(argv)
    init_db()
    with SessionLocal() as db:
        inserted = seed_database(
            db,
            allow_production_manual_seed=args.allow_production_demo_seed,
        )
        counts = {
            "facilities": db.scalar(select(func.count(Facility.id))) or 0,
            "medicines": db.scalar(select(func.count(Medicine.id))) or 0,
            "inventory_batches": db.scalar(select(func.count(InventoryBatch.id))) or 0,
            "consumption_records": db.scalar(select(func.count(ConsumptionRecord.id))) or 0,
            "incoming_shipments": db.scalar(select(func.count(IncomingShipment.id))) or 0,
            "transfer_proposals": db.scalar(select(func.count(TransferProposal.id))) or 0,
            "cold_chain_readings": db.scalar(select(func.count(ColdChainReading.id))) or 0,
            "notifications": db.scalar(select(func.count(Notification.id))) or 0,
        }

    status_msg = "Seeded synthetic data." if inserted else "Already seeded (idempotent no-op)."
    print(status_msg)
    for name, count in counts.items():
        print(f"  {name}: {count}")


if __name__ == "__main__":
    main()
