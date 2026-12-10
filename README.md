# MediSync AI

AI-powered healthcare medicine supply-chain intelligence platform connecting multiple healthcare facilities to monitor inventory batches, track historical consumption, detect expiry and cold-chain excursion risks, and coordinate replenishment and redistribution.

## Architecture Overview

- **Backend (`backend/`)**: Modular FastAPI service with SQLAlchemy 2.x ORM, SQLite with enforced foreign-key constraints (`PRAGMA foreign_keys=ON`), Pydantic v2 validation, layered services (`api -> services -> models`), CSV validation utilities, and Pandas/NumPy analytics support.
- **Frontend (`frontend/`)**: React + Vite application styled with Tailwind CSS and visualized with Recharts. All dashboard KPIs, charts, and tables are populated live from SQLite via the REST API.

## Database Architecture & Entity Relationships

MediSync AI manages **12 relational SQLite tables**:

```mermaid
erDiagram
    facilities ||--o{ users : "assigns"
    facilities ||--o{ inventory_batches : "holds"
    medicines ||--o{ inventory_batches : "stocked_as"
    facilities ||--o{ consumption_records : "logs"
    medicines ||--o{ consumption_records : "dispensed"
    facilities ||--o{ incoming_shipments : "receives"
    medicines ||--o{ incoming_shipments : "replenished"
    facilities ||--o{ transfer_proposals : "source_or_dest"
    medicines ||--o{ transfer_proposals : "transfers"
    inventory_batches ||--o{ transfer_proposals : "sourced_from"
    transfer_proposals ||--o{ transfer_history : "executed_as"
    facilities ||--o{ procurement_recommendations : "orders_for"
    medicines ||--o{ procurement_recommendations : "recommended"
    facilities ||--o{ cold_chain_readings : "monitors"
    inventory_batches ||--o{ cold_chain_readings : "telemetry"
    facilities ||--o{ notifications : "alerts"
    medicines ||--o{ notifications : "references"
    users ||--o{ audit_logs : "performs"
    facilities ||--o{ audit_logs : "scoped_to"
```

### Core Tables
1. `users` — Role-based accounts (`Admin`, `Facility Manager`, `Inventory Manager`)
2. `facilities` — Healthcare facilities across Tamil Nadu with unique `facility_code` and geographic coordinates
3. `medicines` — Standardized pharmaceutical catalog with `medicine_code`, cold-chain flags, stock levels, and lead times
4. `inventory_batches` — Batch-level quantities (`initial_quantity`, `available_quantity`, `reserved_quantity`) with non-negative `CHECK` constraints and expiry validation
5. `consumption_records` — Daily historical dispensing logs (unique per `facility_id`, `medicine_id`, `consumption_date`)
6. `incoming_shipments` — Scheduled, in-transit, delayed, and received deliveries
7. `transfer_proposals` — Inter-facility stock transfer proposals with transit duration and priority
8. `transfer_history` — Immutable execution log of dispatched and received transfers
9. `procurement_recommendations` — Schema ready for predictive replenishment recommendations
10. `cold_chain_readings` — Time-series temperature telemetry with configurable thresholds and excursion classification
11. `notifications` — Operational alerts for low stock, expiry risk, cold-chain excursions, and supplier delays
12. `audit_logs` — Append-only audit trail preserving all inventory mutations

## Setup Instructions

### Prerequisites
- Python 3.11+ (tested on Python 3.12)
- Node.js 18+ and npm

### 1. Backend Setup
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
Copy-Item .env.example .env
```

Before seeding, set `DEMO_USER_PASSWORD` in the local `backend/.env` to a unique
synthetic-only password of at least 12 characters. The seeder refuses to create demo
accounts without it and refuses all seeding when `APP_ENV=production`. No default
demo password is shipped.

> **Note (32-bit Windows Python):** If your Windows Python is 32-bit (`win32`), `pandas` and `scikit-learn` may lack prebuilt binary wheels on PyPI for Python 3.12. The backend analytics service includes an automatic `numpy` fallback so all APIs and tests run cleanly, while 64-bit Python is recommended for full `pandas`/`scikit-learn` wheel installation.

### 2. Database Initialization & Synthetic Data Seeding
Schema initialization uses `app/db/migrations.py` (`initialize_schema`) to create all 12 tables, constraints, and indexes, and enables `PRAGMA foreign_keys=ON`.

```powershell
cd backend
.\.venv\Scripts\python.exe scripts\init_db.py
.\.venv\Scripts\python.exe scripts\seed_db.py
```

`seed_db.py` (and `scripts/generate_synthetic_data.py`) is **idempotent**: rerunning it when data already exists exits safely without inserting duplicate records.

### Synthetic Dataset & Demonstration Scenarios
The seeder populates:
- **5 healthcare facilities in Tamil Nadu, India** (`TN-CHE-001` Chennai, `TN-CBE-002` Coimbatore, `TN-MDU-003` Madurai, `TN-TRY-004` Tiruchirappalli, `TN-SLM-005` Salem)
- **15 medicines** (4 cold-chain vaccines/biologics + 11 essential medicines) with varied supplier lead times
- **60+ inventory batches** (4–5 batches per medicine across facilities)
- **90 days of historical consumption records** (6,750 rows)
- **6 built-in hackathon scenarios**:
  1. **Predicted Shortage**: `TN-CHE-001` has 90 units of `MED-AMX-001` vs ~42/day consumption (~2.1 days supply < 7-day lead time)
  2. **Surplus Inventory**: `TN-CBE-002` holds 4,200 units of `MED-AMX-001`
  3. **Expiry Risk**: `TN-MDU-003` holds 720 vials of `MED-CEF-004` (`BN-MDU-CEF-EXP`) expiring in 16 days with ~8/day local usage
  4. **Redistribution Opportunity**: Pending transfer proposal from `TN-CBE-002` to `TN-CHE-001` (1-day road transit)
  5. **Cold-Chain Excursion**: `TN-TRY-004` batch `BN-TRY-RAB-CC1` logs pre-excursion (`4.1–5.2°C`), excursion (`9.1–13.2°C`), and post-recovery (`4.3–6.4°C`) telemetry + alerts
  6. **Supplier Delay**: Delayed shipment `BN-SLM-INS-901` (`TN-SLM-005`) and `BN-CHE-AMX-902` (`TN-CHE-001`)

### 3. Running Locally
Start FastAPI:
```powershell
cd backend
.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000
```

Start React Frontend:
```powershell
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` for the dashboard and `http://localhost:8000/docs` for Swagger UI.

### Environment Configuration

Backend settings are loaded from environment variables (or `backend/.env` when the
backend is started from that directory). See [backend/.env.example](backend/.env.example)
for the complete local template. Important settings:

- `APP_ENV`: `development`, `test`, or `production`; defaults to `development`.
- `SECRET_KEY`: leave blank for an ephemeral development key; production requires a
  unique value of at least 32 characters from a secret manager.
- `DATABASE_URL`: defaults to local SQLite. The repository currently has no PostgreSQL
  driver or Cloud SQL deployment configuration.
- `SEED_ON_STARTUP`: defaults to `false`; synthetic startup seeding is forbidden in
  production. To seed locally, set `DEMO_USER_PASSWORD` and run `scripts/seed_db.py`.
- `CORS_ORIGINS`: JSON list of exact frontend origins. Set the deployed frontend origin
  explicitly; do not use a wildcard with credentialed requests.
- `ACCESS_TOKEN_EXPIRE_MINUTES`, `LOGIN_RATE_LIMIT_PER_MINUTE`, and
  `LOGIN_IP_RATE_LIMIT_PER_MINUTE` configure token lifetime and in-process login throttles.
- `GEMINI_API_KEY`, `GEMINI_MODEL`, and `AI_ASSISTANT_*` configure the optional
  server-side Gemini integration. Keep the key out of frontend variables and source control.

For production, set `APP_ENV=production`, provide a strong `SECRET_KEY`, set
`SEED_ON_STARTUP=false`, and configure `CORS_ORIGINS`, `DATABASE_URL`, and Gemini
credentials (if needed) through the deployment platform's secret/configuration manager.
The current login throttle is process-local; multi-worker deployments should also apply
shared rate limiting at the API gateway or edge.

## API Endpoint Documentation

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/api/health` | Health check & live SQLite connection verification |
| `GET` | `/api/facilities` | Paginated facilities with search, type filter & live stock totals |
| `GET` | `/api/facilities/{id}` | Single facility details & inventory summary |
| `GET` | `/api/medicines` | Paginated medicines with category/cold-chain filters & smart search |
| `GET` | `/api/medicines/{id}` | Single medicine details & network stock totals |
| `GET` | `/api/inventory` | Paginated batches with smart search (`medicine_name`, `generic_name`, `medicine_code`, `batch_number`, `facility_name`, `facility_code`) & status filters |
| `GET` | `/api/inventory/summary` | Live network/facility KPIs & breakdowns |
| `GET` | `/api/inventory/{id}` | Single inventory batch details |
| `POST` | `/api/inventory` | Create validated inventory batch with audit log entry |
| `PATCH` | `/api/inventory/{id}/adjust` | Transaction-safe stock adjustment preventing negative quantities & logging audit history |
| `GET` | `/api/consumption` | Paginated 90-day consumption records & daily totals |
| `GET` | `/api/shipments` | Paginated incoming shipments & status filtering |
| `GET` | `/api/cold-chain/readings` | Time-series cold-chain readings & excursion counts |
| `POST` | `/api/cold-chain/readings` | Record temperature reading with automatic excursion alert generation |
| `GET` | `/api/notifications` | Paginated operational alerts (low stock, expiry, cold-chain, supplier delay) |

## CSV Bulk Import Foundation
`app/services/csv_import_service.py` provides `validate_csv_payload(db, dataset_type, csv_text)` for `facilities`, `medicines`, `inventory`, and `consumption` CSV uploads—validating missing mandatory columns, ISO dates, negative quantities, unknown `facility_code`/`medicine_code`, and duplicate records.

## MediSync Intelligence Assistant (Step G)
> *"Ask. Understand. Act with confidence."*

An advisory, read-only AI assistant grounded in live MediSync SQLite data and deterministic backend services.

### Architecture
```
User Question -> POST /api/assistant/chat (JWT + Rate Limit + Entity Scope)
  -> Security & Prompt-Injection Guardrails
  -> Deterministic Intent Classification
  -> Controlled Retrieval Tools (8 permission-checked functions reusing Steps A–F)
  -> Verified Structured Context + Hardened System Instruction
  -> Google Gemini Explanation (via isolated BaseLLMProvider / GeminiHTTPProvider)
  -> Output Sanitization & Source Verification
  -> React AI Assistant UI (sources, data/forecast/recommendation badges, warnings)
```

### Gemini Integration & Environment Variables
Configure in `backend/.env` (see [backend/.env.example](file:///C:/Users/tenra/.gemini/antigravity/scratch/medisync-ai/backend/.env.example); never commit real keys):
- `AI_ASSISTANT_ENABLED=true` — Enables or disables the assistant (`true` by default).
- `GEMINI_MODEL=gemini-2.5-flash` — Gemini model identifier.
- `GEMINI_API_KEY=` — Google Gemini Developer API key (read server-side only, sent via `x-goog-api-key` header, never exposed to the frontend or logged).
- Optional tuning: `AI_ASSISTANT_TIMEOUT_SECONDS=20.0`, `AI_ASSISTANT_MAX_HISTORY_TURNS=8`, `AI_ASSISTANT_MAX_MESSAGE_CHARS=1200`, `AI_ASSISTANT_RATE_LIMIT_PER_MINUTE=30`.

> **32-bit Windows Python 3.12 note:** `GeminiHTTPProvider` uses the already-pinned `httpx` client directly against the official Google Gemini Developer REST API behind `BaseLLMProvider`, avoiding `cryptography` source-build failures on `win32` while keeping the provider cleanly swappable. If `GEMINI_API_KEY` is unset, the app starts normally, non-AI routes remain available, `GET /api/assistant/status` reports `NOT_CONFIGURED`, and `POST /api/assistant/chat` returns HTTP `503` without fabricating answers.

### Endpoints & Retrieval Tools
- `GET /api/assistant/status` — Safe readiness check (no credentials returned).
- `POST /api/assistant/chat` — Authenticated grounded chat (`message`, bounded `history`, optional `facility_id`/`medicine_id`).
- Controlled retrieval tools in `app/services/assistant_retrieval_service.py`:
  1. `get_inventory_summary`
  2. `get_low_stock_medicines`
  3. `get_stockout_forecasts`
  4. `get_expiring_batches`
  5. `get_redistribution_recommendations`
  6. `get_procurement_recommendations`
  7. `get_facility_summary`
  8. `get_recommendation_details`

### Security & Prompt-Injection Protections
- Every request enforces JWT authentication and `resolve_facility_scope` / `assert_facility_access`. Non-Admin users cannot query other facilities via `facility_id`, message text, or conversation history.
- The assistant has no SQL access and no write/approval tools; mutation commands (approving/rejecting transfers or procurement, adjusting batches) are refused.
- Prompt-injection, secret-extraction, and arbitrary SQL patterns are blocked before retrieval/LLM invocation; retrieved DB records and history are wrapped in untrusted data delimiters; outputs are sanitized against credential patterns; `AuditLog` records safe metadata (`intent`, `tools_used`, `sources_count`, `blocked`) without raw prompts or keys.

### Running Locally & Known Limitations
1. Set `GEMINI_API_KEY` in `backend/.env` (optional; app runs without it and reports the assistant as unconfigured).
2. Start backend (`.\.venv\Scripts\uvicorn.exe app.main:app --reload --port 8000`) and frontend (`npm run dev`), then open **AI Assistant** in the sidebar.
3. **Limitations:** Conversation history is held per-session on the frontend (cleared on logout/user switch); live Gemini responses require outbound HTTPS access and a valid `GEMINI_API_KEY`; unit tests mock `BaseLLMProvider` / `httpx` for deterministic offline execution.

## Testing

Run the complete backend suite from `backend/` and the frontend suite/build from
`frontend/`:

```powershell
python -m pytest -q
npm test
npm run build
```

The optional live-backend frontend contract tests require `VITE_LIVE_API_URL`,
`VITE_LIVE_EMAIL`, and `VITE_LIVE_PASSWORD`; without them, those tests are skipped.
The repository contains synthetic demonstration and test records only—never use real
patient information in seed data or tests.

## Render Deployment (PostgreSQL + FastAPI Web Service + React Static Site)

A Blueprint template is provided in [`render.yaml`](render.yaml) for deploying three Render resources without modifying local SQLite defaults:

1. **Render PostgreSQL (`medisync-db`)**
2. **Render Web Service (`medisync-backend`, Root Directory: `backend`)**
   - **Build Command:** `pip install -r requirements.txt`
   - **Start Command:** `python scripts/init_db.py && uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - **Health Check Path:** `/api/health`
   - **Required Environment Variables:**
     - `PYTHON_VERSION=3.12.8`
     - `APP_ENV=production`
     - `SEED_ON_STARTUP=false` (enforced; startup auto-seeding is disabled in production)
     - `DATABASE_URL` — from Render PostgreSQL connection string (`postgres://` and `postgresql://` are both supported; `psycopg[binary]` is used on Linux and `pg8000` is supported cross-platform)
     - `SECRET_KEY` — 32+ random characters (auto-generated in `render.yaml`)
     - `CORS_ORIGINS` — exact frontend origin (e.g. `https://medisync-frontend.onrender.com` or comma-separated list; wildcard `*` is rejected in production)
     - `GEMINI_API_KEY` — optional server-side Google Gemini Developer API key (never exposed to the frontend)
     - `GEMINI_MODEL=gemini-2.5-flash`
     - `AI_ASSISTANT_ENABLED=true`
3. **Render Static Site (`medisync-frontend`, Root Directory: `frontend`)**
   - **Build Command:** `npm ci && npm run build`
   - **Publish Directory:** `dist`
   - **Rewrite Rule:** `/*` -> `/index.html`
   - **Environment Variables:**
     - `NODE_VERSION=20`
     - `VITE_API_BASE_URL=https://<your-backend-service>.onrender.com/api`

### Safe Production Schema Initialization & Demo Seeding

- Schema initialization runs safely and idempotently via `python scripts/init_db.py` (which creates all 12 ORM tables and applies dialect-compatible additive migrations).
- Automatic startup seeding (`SEED_ON_STARTUP=true`) is blocked when `APP_ENV=production`.
- To intentionally populate the empty production PostgreSQL database with the Tamil Nadu synthetic demo dataset (and demo accounts):
  1. Temporarily set a unique, strong `DEMO_USER_PASSWORD` (12+ characters, non-placeholder) in the backend service environment or your Render Shell session.
  2. Run inside the backend service (`backend/`):
     ```bash
     python scripts/seed_db.py --allow-production-demo-seed
     ```
  3. Unset `DEMO_USER_PASSWORD` afterward if not needed. Rerunning the command is an idempotent no-op once `facilities` contains records.

### Creating the First Admin Without Shell Access (Render free plan)

Production never seeds users, so a fresh production database has **no accounts** and every login
returns `Invalid email or password.` `scripts/bootstrap_admin.py` creates exactly one `Admin`
account from environment variables. It is not an HTTP endpoint, never seeds demo data, never
overwrites any password, never promotes or reactivates existing users, and does nothing if an
`Admin` already exists.

**Enable (temporarily):**

1. Commit and push this code so the deployed service contains `scripts/bootstrap_admin.py`.
2. Backend service -> **Environment**: add `BOOTSTRAP_ADMIN_EMAIL`, `BOOTSTRAP_ADMIN_PASSWORD`
   (12-128 characters, no leading/trailing spaces, not a placeholder) and optionally
   `BOOTSTRAP_ADMIN_FULL_NAME`. The email is stored lower-cased.
3. Backend service -> **Settings -> Build & Deploy -> Start Command**, set:
   ```
   python scripts/init_db.py && python scripts/bootstrap_admin.py && uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```
4. Save and make sure a deploy runs (Manual Deploy -> Deploy latest commit if none starts).
5. Check the **Logs** for a `[bootstrap-admin]` line (passwords and hashes are never printed).
   If the script fails (invalid configuration, email already used by a non-Admin, database error)
   it exits non-zero, commits nothing, and the deploy fails.

**Disable (immediately after the log shows `Created Admin account ...` or `Admin account ... already exists`):**

1. Delete `BOOTSTRAP_ADMIN_PASSWORD` (and the other `BOOTSTRAP_ADMIN_*` variables) from **Environment**.
2. Restore the normal Start Command:
   ```
   python scripts/init_db.py && uvicorn app.main:app --host 0.0.0.0 --port $PORT
   ```
3. Save and redeploy. Leaving the temporary command in place is harmless once an Admin exists
   (the script just reports "Nothing to do"), but restore it anyway.

The application has no change-password endpoint, so choose a strong, unique password; only its
PBKDF2 hash is stored in the database. The script reads real process environment variables only
(not `.env` files).

## Google Cloud Deployment Readiness

No Firebase Hosting, Cloud Run, Cloud SQL, or CI deployment configuration is included.
Gemini can be enabled by providing `GEMINI_API_KEY` and outbound HTTPS; no live Google
service credentials are included or verified here. PostgreSQL connection settings (`psycopg`
on Linux, `pg8000` cross-platform) and Render deployment configuration (`render.yaml`) are
included, but no cloud resources are deployed or provisioned automatically.
