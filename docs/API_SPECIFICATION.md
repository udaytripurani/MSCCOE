# MSCCOE — REST API Specification

Base URL: `/api/v1` · Interactive OpenAPI docs: `/docs`

## 1. Project & Construction APIs

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/projects` | List all projects with computed progress, remaining cost-to-handover & checklist counts |
| `POST` | `/projects` | Create a new construction project |
| `GET` | `/projects/{id}` | Full project detail including milestones, DAG edges, commitments, progress history & handover status |
| `PATCH` | `/projects/{id}` | Update project fields (priority, lock, pause policy, costs) |
| `GET` | `/projects/{id}/milestones` | List project milestones with remaining costs and resource needs |
| `POST` | `/projects/{id}/milestones` | Create a milestone |
| `PATCH` | `/milestones/{id}` | Update milestone duration, status, cost, lock date, or verification |
| `POST` | `/milestones/{id}/dependencies` | Add FS/SS/FF/SF dependency (validates same project & rejects cycles) |
| `GET` | `/projects/{id}/handover-status` | Check mandatory handover readiness |
| `PATCH` | `/handover-checks/{id}` | Verify, reject, or waive a handover checklist item |
| `POST` | `/projects/{id}/progress` | Record daily verified physical & financial progress |

## 2. Financial APIs

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/finance/cash-position` | Current cash balances across accounts, confirmed/base/optimistic expected receipts & obligations |
| `POST` | `/finance/cash-snapshots` | Record a bank balance snapshot |
| `GET` | `/finance/transactions` | List actual bank ledger transactions |
| `POST` | `/finance/transactions/import` | Bulk JSON transaction import with duplicate reference rejection |
| `GET` | `/finance/receipts` | List expected cash receipt forecasts |
| `POST` | `/finance/receipts` | Add expected cash receipt |
| `PATCH` | `/finance/receipts/{id}` | Update expected date, probability, confidence, or status |
| `GET` | `/finance/obligations` | List vendor payment obligations with outstanding balances |
| `POST` | `/finance/obligations` | Create payment obligation |
| `POST` | `/finance/payments` | Record actual payment (enforces overpayment guard unless `exception_reason` supplied) |
| `GET` | `/finance/vendors` | List vendor master records |
| `GET` | `/finance/commitments` | List site-level contractual & preservation commitments |

## 3. Optimization, What-If & Governance APIs

| Method | Endpoint | Description |
| --- | --- | --- |
| `POST` | `/optimization/runs` | Execute a rolling-horizon MILP run across scenarios with independent validation |
| `GET` | `/optimization/runs` | List recent optimization runs |
| `GET` | `/optimization/runs/{id}` | Get run status, request & diagnostics |
| `GET` | `/optimization/runs/{id}/results` | Get full scenario outputs, daily cash tables, allocations & handovers |
| `GET` | `/optimization/runs/{id}/diagnostics` | Get stage logs, bottlenecks, validator checks & infeasibility hints |
| `POST` | `/optimization/runs/{id}/what-if` | Run counterfactual simulation and return side-by-side delta comparison |
| `GET` | `/optimization/compare` | Compare any two runs (`baseline_run_id`, `what_if_run_id`) |
| `GET` | `/recommendations` | List generated recommendations |
| `GET` | `/recommendations/{id}` | Full recommendation including schedule plan, granular allocations, approvals & overrides |
| `POST` | `/recommendations/{id}/approve` | Approve recommendation (creates immutable approval record; supersedes prior approved plan) |
| `POST` | `/recommendations/{id}/reject` | Reject recommendation (immutable audit record) |
| `POST` | `/recommendations/{id}/override` | Record management override with mandatory `reason` |

## 4. Platform, Resources, Validation & CSV Ingestion APIs

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/dashboard/overview` | Unified Page 1 portfolio overview payload |
| `GET` | `/resources` | List shared resource types and capacity summary |
| `POST` | `/resources/capacity` | Update daily resource capacity over a date range |
| `GET` | `/validation` | Run all financial, construction, cycle & freshness validation checks |
| `GET` | `/audit` | Query append-only audit log |
| `POST` | `/imports/transactions-csv` | Upload CSV of bank transactions with row-level error report |
| `POST` | `/imports/receipts-csv` | Upload CSV of expected receipts with row-level error report |
| `GET` | `/imports/batches` | List import history batches |
| `POST` | `/admin/seed-demo` | Initialize or reset illustrative 7-site demo portfolio |
| `GET` | `/health` | Service & solver health check |
