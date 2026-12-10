"""CSV bulk-import validation foundation for facilities, medicines, inventory, and consumption."""

import csv
from dataclasses import dataclass, field
from datetime import date
import io
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ConsumptionRecord, Facility, InventoryBatch, Medicine

MANDATORY_COLUMNS: dict[str, set[str]] = {
    "facilities": {
        "facility_code",
        "facility_name",
        "facility_type",
        "address",
        "city",
        "state",
        "latitude",
        "longitude",
        "contact_person",
        "contact_number",
    },
    "medicines": {
        "medicine_code",
        "medicine_name",
        "generic_name",
        "category",
        "dosage_form",
        "strength",
        "unit_of_measure",
        "requires_cold_chain",
        "minimum_stock_level",
        "safety_stock_level",
        "standard_supplier_lead_time",
    },
    "inventory": {
        "facility_code",
        "medicine_code",
        "batch_number",
        "manufacturing_date",
        "expiry_date",
        "received_date",
        "initial_quantity",
        "available_quantity",
        "reserved_quantity",
        "unit_cost",
        "storage_location",
    },
    "consumption": {
        "facility_code",
        "medicine_code",
        "consumption_date",
        "quantity_consumed",
    },
}


@dataclass
class CsvValidationError:
    row_number: int
    field: str
    code: str
    message: str


@dataclass
class CsvValidationResult:
    dataset_type: str
    valid_rows: list[dict[str, Any]] = field(default_factory=list)
    errors: list[CsvValidationError] = field(default_factory=list)

    @property
    def is_valid(self) -> bool:
        return len(self.errors) == 0


def _parse_iso_date(raw: str | None, field_name: str, row_num: int, errors: list[CsvValidationError]) -> date | None:
    if not raw or not raw.strip():
        errors.append(
            CsvValidationError(row_num, field_name, "MISSING_VALUE", f"Missing date value for '{field_name}'.")
        )
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        errors.append(
            CsvValidationError(
                row_num,
                field_name,
                "INVALID_DATE",
                f"Invalid ISO date '{raw}' for '{field_name}' (expected YYYY-MM-DD).",
            )
        )
        return None


def _parse_non_negative_int(
    raw: str | None, field_name: str, row_num: int, errors: list[CsvValidationError]
) -> int | None:
    if raw is None or not raw.strip():
        errors.append(
            CsvValidationError(row_num, field_name, "MISSING_VALUE", f"Missing integer value for '{field_name}'.")
        )
        return None
    try:
        val = int(raw.strip())
    except ValueError:
        errors.append(
            CsvValidationError(row_num, field_name, "INVALID_INTEGER", f"'{raw}' is not a valid integer.")
        )
        return None
    if val < 0:
        errors.append(
            CsvValidationError(row_num, field_name, "NEGATIVE_QUANTITY", f"'{field_name}' cannot be negative.")
        )
        return None
    return val


def validate_csv_payload(db: Session, dataset_type: str, csv_text: str) -> CsvValidationResult:
    """Validate CSV structure, dates, quantities, foreign codes, and duplicate rows."""
    if dataset_type not in MANDATORY_COLUMNS:
        raise ValueError(f"Unsupported CSV dataset type '{dataset_type}'.")

    result = CsvValidationResult(dataset_type=dataset_type)
    reader = csv.DictReader(io.StringIO(csv_text.strip()))
    if not reader.fieldnames:
        result.errors.append(
            CsvValidationError(0, "header", "EMPTY_CSV", "CSV header row is missing.")
        )
        return result

    present_cols = {col.strip() for col in reader.fieldnames if col}
    missing_cols = sorted(MANDATORY_COLUMNS[dataset_type] - present_cols)
    if missing_cols:
        result.errors.append(
            CsvValidationError(
                0,
                ",".join(missing_cols),
                "MISSING_MANDATORY_COLUMNS",
                f"Missing mandatory columns: {', '.join(missing_cols)}.",
            )
        )
        return result

    known_facilities = set(db.scalars(select(Facility.facility_code)).all())
    known_medicines = set(db.scalars(select(Medicine.medicine_code)).all())
    known_batches = set(db.scalars(select(InventoryBatch.batch_number)).all())

    fac_code_to_id = dict(db.execute(select(Facility.facility_code, Facility.id)).all())
    med_code_to_id = dict(db.execute(select(Medicine.medicine_code, Medicine.id)).all())
    existing_consumption = set(
        db.execute(
            select(
                ConsumptionRecord.facility_id,
                ConsumptionRecord.medicine_id,
                ConsumptionRecord.consumption_date,
            )
        ).all()
    )

    seen_keys: set[Any] = set()

    for idx, raw_row in enumerate(reader, start=2):
        row = {k.strip(): (v.strip() if v is not None else "") for k, v in raw_row.items() if k}
        row_errors: list[CsvValidationError] = []

        if dataset_type == "facilities":
            code = row.get("facility_code", "")
            if not code:
                row_errors.append(CsvValidationError(idx, "facility_code", "MISSING_VALUE", "facility_code is required."))
            elif code in known_facilities or code in seen_keys:
                row_errors.append(CsvValidationError(idx, "facility_code", "DUPLICATE_RECORD", f"Duplicate facility_code '{code}'."))
            seen_keys.add(code)
            try:
                lat = float(row.get("latitude", ""))
                lon = float(row.get("longitude", ""))
                if not (-90 <= lat <= 90) or not (-180 <= lon <= 180):
                    row_errors.append(CsvValidationError(idx, "coordinates", "INVALID_COORDINATES", "Latitude/longitude out of range."))
            except ValueError:
                row_errors.append(CsvValidationError(idx, "coordinates", "INVALID_NUMBER", "Latitude and longitude must be numbers."))

        elif dataset_type == "medicines":
            code = row.get("medicine_code", "")
            if not code:
                row_errors.append(CsvValidationError(idx, "medicine_code", "MISSING_VALUE", "medicine_code is required."))
            elif code in known_medicines or code in seen_keys:
                row_errors.append(CsvValidationError(idx, "medicine_code", "DUPLICATE_RECORD", f"Duplicate medicine_code '{code}'."))
            seen_keys.add(code)
            _parse_non_negative_int(row.get("minimum_stock_level"), "minimum_stock_level", idx, row_errors)
            _parse_non_negative_int(row.get("safety_stock_level"), "safety_stock_level", idx, row_errors)
            lead = _parse_non_negative_int(row.get("standard_supplier_lead_time"), "standard_supplier_lead_time", idx, row_errors)
            if lead is not None and lead < 1:
                row_errors.append(CsvValidationError(idx, "standard_supplier_lead_time", "INVALID_VALUE", "Lead time must be >= 1."))

        elif dataset_type == "inventory":
            f_code = row.get("facility_code", "")
            m_code = row.get("medicine_code", "")
            b_num = row.get("batch_number", "")
            if f_code not in known_facilities:
                row_errors.append(CsvValidationError(idx, "facility_code", "UNKNOWN_FACILITY_CODE", f"Unknown facility_code '{f_code}'."))
            if m_code not in known_medicines:
                row_errors.append(CsvValidationError(idx, "medicine_code", "UNKNOWN_MEDICINE_CODE", f"Unknown medicine_code '{m_code}'."))
            if not b_num:
                row_errors.append(CsvValidationError(idx, "batch_number", "MISSING_VALUE", "batch_number is required."))
            elif b_num in known_batches or b_num in seen_keys:
                row_errors.append(CsvValidationError(idx, "batch_number", "DUPLICATE_RECORD", f"Duplicate batch_number '{b_num}'."))
            seen_keys.add(b_num)

            mfg = _parse_iso_date(row.get("manufacturing_date"), "manufacturing_date", idx, row_errors)
            exp = _parse_iso_date(row.get("expiry_date"), "expiry_date", idx, row_errors)
            recv = _parse_iso_date(row.get("received_date"), "received_date", idx, row_errors)
            if mfg and exp and exp <= mfg:
                row_errors.append(CsvValidationError(idx, "expiry_date", "INVALID_EXPIRY", "expiry_date must be after manufacturing_date."))
            if mfg and recv and recv < mfg:
                row_errors.append(CsvValidationError(idx, "received_date", "INVALID_RECEIVED_DATE", "received_date cannot precede manufacturing_date."))

            init_q = _parse_non_negative_int(row.get("initial_quantity"), "initial_quantity", idx, row_errors)
            avail_q = _parse_non_negative_int(row.get("available_quantity"), "available_quantity", idx, row_errors)
            res_q = _parse_non_negative_int(row.get("reserved_quantity"), "reserved_quantity", idx, row_errors)
            if init_q is not None and avail_q is not None and res_q is not None and (avail_q + res_q > init_q):
                row_errors.append(CsvValidationError(idx, "available_quantity", "QUANTITY_EXCEEDS_INITIAL", "available + reserved cannot exceed initial_quantity."))

        elif dataset_type == "consumption":
            f_code = row.get("facility_code", "")
            m_code = row.get("medicine_code", "")
            if f_code not in known_facilities:
                row_errors.append(CsvValidationError(idx, "facility_code", "UNKNOWN_FACILITY_CODE", f"Unknown facility_code '{f_code}'."))
            if m_code not in known_medicines:
                row_errors.append(CsvValidationError(idx, "medicine_code", "UNKNOWN_MEDICINE_CODE", f"Unknown medicine_code '{m_code}'."))
            c_date = _parse_iso_date(row.get("consumption_date"), "consumption_date", idx, row_errors)
            _parse_non_negative_int(row.get("quantity_consumed"), "quantity_consumed", idx, row_errors)

            if c_date and f_code in fac_code_to_id and m_code in med_code_to_id:
                key = (fac_code_to_id[f_code], med_code_to_id[m_code], c_date)
                if key in existing_consumption or key in seen_keys:
                    row_errors.append(
                        CsvValidationError(idx, "consumption_date", "DUPLICATE_RECORD", f"Duplicate consumption record for {f_code}/{m_code} on {c_date}.")
                    )
                seen_keys.add(key)

        if row_errors:
            result.errors.extend(row_errors)
        else:
            result.valid_rows.append(row)

    return result
