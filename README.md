# MSCCOE — Multi-Site Construction Capital Optimization Engine

Decision-support platform for optimizing daily capital allocation and construction milestone scheduling across **5–10 building projects** over a **90-day rolling horizon** using **Pyomo + HiGHS MILP**, **FastAPI**, **SQLite**, and a **mobile-compatible React dashboard**.

> **Important:** Out of the box, the application seeds an **illustrative 7-site Indian construction portfolio** (INR ₹) so every optimization scenario, chart, and workflow runs immediately. Replace with validated real project data (Section 23 of the Technical Design Document) before operational use.

## Deliverables Included

- **Executable Database DDL:** [`backend/app/db/schema.sql`](backend/app/db/schema.sql) — all core project, financial, resource, optimization, governance, and import tables with foreign keys, `CHECK` constraints, indexes, and immutability/handover-gate triggers.
- **Complete MILP Formulation:** [`docs/MILP_FORMULATION.md`](docs/MILP_FORMULATION.md) — sparse, Lakh-scaled formulation with FS/SS/FF/SF dependencies, shared resources, site preservation, statutory handover gates, interruption costs, linearized schedule continuity, and 4-stage lexicographic optimization.
- **Pyomo + HiGHS Engine & Independent Validator:** [`backend/app/optimizer/`](backend/app/optimizer/) — immutable snapshot loader, sparse MILP builder, pluggable lexicographic solver wrapper, pure-Python independent solution validator, and what-if comparison orchestrator.
- **FastAPI REST Backend:** [`backend/app/api/`](backend/app/api/) & [`docs/API_SPECIFICATION.md`](docs/API_SPECIFICATION.md) — full Project, Financial, Optimization, What-If, Approval/Override, Validation, CSV Import, and Audit Trail endpoints.
- **Mobile-Compatible React Dashboard:** [`frontend/`](frontend/) — responsive architectural executive UI featuring desktop sidebar, slide-out mobile drawer, mobile bottom quick-nav bar, bottom-sheet modals, interactive SVG cash-flow charts, Gantt timelines, and all 6 required pages:
  1. Portfolio Overview
  2. Project Details & Handover Checklist
  3. Cash-Flow Timeline & Daily Ledger
  4. Recommended Allocation & Master Gantt
  5. What-If Counterfactual Simulator
  6. Approvals, Validation, CSV Import & Audit Log
- **Automated Test Suite:** [`backend/tests/`](backend/tests/) — unit validation tests, Optimization Tests **A–G** from Section 17.2, and end-to-end API/workflow integration tests.
- **Docker Deployment:** [`docker-compose.yml`](docker-compose.yml), [`backend/Dockerfile`](backend/Dockerfile), and [`frontend/Dockerfile`](frontend/Dockerfile).

## Quick Start (Local)

### 1. Backend (FastAPI + Pyomo + HiGHS)

```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

On first startup, SQLite initializes at `backend/data/msccoe.db`, seeds the illustrative 7-site portfolio, and runs the initial 90-day multi-scenario optimization. API docs are available at `http://localhost:8000/docs`.

### 2. Frontend (React + Vite)

```bash
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` on desktop or mobile (Vite binds to `0.0.0.0` and proxies `/api` to FastAPI on port `8000`).

### 3. Docker Compose

```bash
docker compose up --build
```

- Dashboard: `http://localhost:3000`
- Backend API: `http://localhost:8000/docs`

## Running Tests

```bash
cd backend
.venv/bin/pytest
```

## Key Modeling & Safety Controls

- **No double counting:** Receipts already marked `received` or linked to a bank transaction are excluded from forecasts; obligations flagged `included_in_milestone_cost` are excluded from duplicate outflow summation.
- **Strict handover gates:** SQLite triggers and MILP constraints prevent marking or counting a project as handed over while mandatory milestones or statutory/utility requirements remain unverified.
- **Independent verification:** Every optimization result is verified by a pure-Python validator outside Pyomo before generating recommendations.
- **Immutable governance trail:** SQLite triggers block updates and deletions on `approval` and `audit_log` records.
- **Management approval required:** The optimizer only creates recommendations; it never executes payments independently.