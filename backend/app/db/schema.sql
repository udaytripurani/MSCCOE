-- ============================================================================
-- Multi-Site Construction Capital Optimization Engine (MSCCOE)
-- Complete Executable Database DDL (SQLite 3.35+)
-- Version: 1.0
--
-- Conventions:
--   * All primary keys are UUID strings (TEXT).
--   * Monetary columns use NUMERIC(18,2) and are parsed with exact Decimal
--     arithmetic in the application layer (never binary float math).
--   * Dates use ISO-8601 DATE strings (YYYY-MM-DD).
--   * Timestamps use ISO-8601 UTC TIMESTAMPTZ strings.
--   * JSONB columns store validated JSON text payloads.
--   * Foreign keys are strictly enforced via PRAGMA foreign_keys = ON.
-- ============================================================================

PRAGMA foreign_keys = ON;

-- ============================================================================
-- A. PROJECT AND CONSTRUCTION TABLES
-- ============================================================================

CREATE TABLE IF NOT EXISTS project (
    project_id           TEXT PRIMARY KEY,
    project_code         VARCHAR(30) NOT NULL UNIQUE,
    name                 VARCHAR(150) NOT NULL,
    location             TEXT NOT NULL DEFAULT '',
    status               VARCHAR(30) NOT NULL DEFAULT 'active'
                         CHECK (status IN ('planning', 'active', 'paused', 'handover_ready', 'handed_over', 'cancelled')),
    target_handover_date DATE,
    priority_rank        INTEGER NOT NULL DEFAULT 100 CHECK (priority_rank >= 1),
    is_locked            INTEGER NOT NULL DEFAULT 0 CHECK (is_locked IN (0, 1)),
    pause_allowed        INTEGER NOT NULL DEFAULT 1 CHECK (pause_allowed IN (0, 1)),
    interruption_cost    NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (interruption_cost >= 0),
    general_site_cost    NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (general_site_cost >= 0),
    approval_overhead    NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (approval_overhead >= 0),
    delay_penalty_daily  NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (delay_penalty_daily >= 0),
    currency             CHAR(3) NOT NULL DEFAULT 'INR',
    source_ref           TEXT,
    last_verified_at     TEXT,
    owner_name           VARCHAR(100),
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    updated_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS project_milestone (
    milestone_id         TEXT PRIMARY KEY,
    project_id           TEXT NOT NULL,
    code                 VARCHAR(40) NOT NULL,
    name                 VARCHAR(150) NOT NULL,
    category             VARCHAR(40) NOT NULL DEFAULT 'construction'
                         CHECK (category IN (
                             'structure', 'masonry_plaster', 'electrical', 'plumbing',
                             'finishes', 'lifts_equipment', 'utilities', 'external_works',
                             'inspection', 'approval', 'snagging', 'documentation', 'construction'
                         )),
    duration_days        INTEGER NOT NULL CHECK (duration_days >= 0),
    remaining_duration_days INTEGER NOT NULL DEFAULT 0 CHECK (remaining_duration_days >= 0),
    is_mandatory         INTEGER NOT NULL DEFAULT 1 CHECK (is_mandatory IN (0, 1)),
    status               VARCHAR(30) NOT NULL DEFAULT 'not_started'
                         CHECK (status IN ('not_started', 'in_progress', 'completed', 'suspended', 'blocked')),
    actual_progress      NUMERIC(5,2) NOT NULL DEFAULT 0 CHECK (actual_progress >= 0 AND actual_progress <= 100),
    financial_progress   NUMERIC(5,2) NOT NULL DEFAULT 0 CHECK (financial_progress >= 0 AND financial_progress <= 100),
    fixed_start_cost     NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (fixed_start_cost >= 0),
    planned_start        DATE,
    actual_start         DATE,
    actual_finish        DATE,
    locked_start_date    DATE,
    expenditure_profile  TEXT, -- Optional JSON array of daily fractions summing to 1.0
    is_verified          INTEGER NOT NULL DEFAULT 0 CHECK (is_verified IN (0, 1)),
    verified_by          TEXT,
    evidence_uri         TEXT,
    source_ref           TEXT,
    last_updated         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (project_id, code),
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE CASCADE,
    CHECK (actual_finish IS NULL OR actual_start IS NULL OR actual_finish >= actual_start)
);

CREATE TABLE IF NOT EXISTS milestone_dependency (
    dependency_id        TEXT PRIMARY KEY,
    predecessor_id       TEXT NOT NULL,
    successor_id         TEXT NOT NULL,
    dependency_type      VARCHAR(20) NOT NULL DEFAULT 'FS'
                         CHECK (dependency_type IN ('FS', 'SS', 'FF', 'SF')),
    lag_days             INTEGER NOT NULL DEFAULT 0 CHECK (lag_days >= 0),
    source_ref           TEXT,
    UNIQUE (predecessor_id, successor_id),
    CHECK (predecessor_id <> successor_id),
    FOREIGN KEY (predecessor_id) REFERENCES project_milestone(milestone_id) ON DELETE CASCADE,
    FOREIGN KEY (successor_id) REFERENCES project_milestone(milestone_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS milestone_cost (
    cost_id              TEXT PRIMARY KEY,
    milestone_id         TEXT NOT NULL,
    cost_category        VARCHAR(50) NOT NULL,
    estimated_remaining  NUMERIC(18,2) NOT NULL CHECK (estimated_remaining >= 0),
    baseline_budget      NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (baseline_budget >= 0),
    amount_paid          NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (amount_paid >= 0),
    currency             CHAR(3) NOT NULL DEFAULT 'INR',
    confidence_class     VARCHAR(20) NOT NULL DEFAULT 'high'
                         CHECK (confidence_class IN ('confirmed', 'high', 'medium', 'low')),
    source_ref           TEXT,
    last_updated         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (milestone_id) REFERENCES project_milestone(milestone_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS resource_type (
    resource_type_id     TEXT PRIMARY KEY,
    name                 VARCHAR(100) NOT NULL UNIQUE,
    unit                 VARCHAR(30) NOT NULL,
    is_shared            INTEGER NOT NULL DEFAULT 1 CHECK (is_shared IN (0, 1)),
    description          TEXT
);

CREATE TABLE IF NOT EXISTS milestone_resource (
    requirement_id       TEXT PRIMARY KEY,
    milestone_id         TEXT NOT NULL,
    resource_type_id     TEXT NOT NULL,
    quantity             NUMERIC(12,2) NOT NULL CHECK (quantity > 0),
    usage_profile        TEXT, -- JSON array of daily resource units relative to milestone start
    UNIQUE (milestone_id, resource_type_id),
    FOREIGN KEY (milestone_id) REFERENCES project_milestone(milestone_id) ON DELETE CASCADE,
    FOREIGN KEY (resource_type_id) REFERENCES resource_type(resource_type_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS handover_requirement (
    requirement_id       TEXT PRIMARY KEY,
    project_id           TEXT NOT NULL,
    milestone_id         TEXT, -- Optional milestone whose completion satisfies this requirement
    requirement_type     VARCHAR(50) NOT NULL
                         CHECK (requirement_type IN ('construction', 'statutory', 'utility', 'inspection', 'snagging', 'documentation')),
    description          TEXT NOT NULL,
    is_mandatory         INTEGER NOT NULL DEFAULT 1 CHECK (is_mandatory IN (0, 1)),
    source_ref           TEXT,
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE CASCADE,
    FOREIGN KEY (milestone_id) REFERENCES project_milestone(milestone_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS handover_check (
    check_id             TEXT PRIMARY KEY,
    requirement_id       TEXT NOT NULL,
    status               VARCHAR(20) NOT NULL DEFAULT 'pending'
                         CHECK (status IN ('pending', 'in_progress', 'verified', 'rejected', 'waived')),
    verified_by          TEXT,
    verified_at          TEXT,
    evidence_uri         TEXT,
    notes                TEXT,
    FOREIGN KEY (requirement_id) REFERENCES handover_requirement(requirement_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS progress_update (
    update_id            TEXT PRIMARY KEY,
    project_id           TEXT NOT NULL,
    milestone_id         TEXT,
    physical_progress    NUMERIC(5,2) NOT NULL CHECK (physical_progress >= 0 AND physical_progress <= 100),
    financial_progress   NUMERIC(5,2) NOT NULL CHECK (financial_progress >= 0 AND financial_progress <= 100),
    reported_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    reported_by          TEXT NOT NULL DEFAULT 'site_engineer',
    verification_status  VARCHAR(20) NOT NULL DEFAULT 'verified'
                         CHECK (verification_status IN ('pending', 'verified', 'disputed')),
    evidence_uri         TEXT,
    notes                TEXT,
    source_ref           TEXT,
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE CASCADE,
    FOREIGN KEY (milestone_id) REFERENCES project_milestone(milestone_id) ON DELETE CASCADE
);

-- ============================================================================
-- B. FINANCIAL TABLES
-- ============================================================================

CREATE TABLE IF NOT EXISTS cash_account (
    account_id           TEXT PRIMARY KEY,
    account_name         VARCHAR(100) NOT NULL UNIQUE,
    bank_name            VARCHAR(100) NOT NULL DEFAULT '',
    account_number_mask  VARCHAR(30) NOT NULL DEFAULT '',
    account_type         VARCHAR(30) NOT NULL DEFAULT 'operating'
                         CHECK (account_type IN ('operating', 'escrow', 'reserve', 'petty_cash')),
    currency             CHAR(3) NOT NULL DEFAULT 'INR',
    is_restricted        INTEGER NOT NULL DEFAULT 0 CHECK (is_restricted IN (0, 1)),
    is_active            INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1))
);

CREATE TABLE IF NOT EXISTS cash_snapshot (
    snapshot_id          TEXT PRIMARY KEY,
    account_id           TEXT NOT NULL,
    balance              NUMERIC(18,2) NOT NULL,
    available_balance    NUMERIC(18,2) NOT NULL,
    earmarked_balance    NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (earmarked_balance >= 0),
    as_of                TEXT NOT NULL,
    source_ref           TEXT,
    FOREIGN KEY (account_id) REFERENCES cash_account(account_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS cash_transaction (
    transaction_id       TEXT PRIMARY KEY,
    account_id           TEXT NOT NULL,
    project_id           TEXT,
    transaction_type     VARCHAR(20) NOT NULL
                         CHECK (transaction_type IN ('inflow', 'outflow', 'transfer_in', 'transfer_out', 'opening')),
    amount               NUMERIC(18,2) NOT NULL CHECK (amount >= 0),
    transaction_date     DATE NOT NULL,
    reference            VARCHAR(100) NOT NULL UNIQUE,
    description          TEXT DEFAULT '',
    source               VARCHAR(30) NOT NULL DEFAULT 'bank_import',
    source_ref           TEXT,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (account_id) REFERENCES cash_account(account_id) ON DELETE RESTRICT,
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS cash_receipt_forecast (
    receipt_id           TEXT PRIMARY KEY,
    project_id           TEXT,
    payer_name           VARCHAR(150) DEFAULT '',
    expected_date        DATE NOT NULL,
    amount               NUMERIC(18,2) NOT NULL CHECK (amount > 0),
    currency             CHAR(3) NOT NULL DEFAULT 'INR',
    probability          NUMERIC(5,4) NOT NULL CHECK (probability >= 0 AND probability <= 1),
    confidence_class     VARCHAR(20) NOT NULL
                         CHECK (confidence_class IN ('received', 'confirmed', 'high', 'medium', 'low')),
    status               VARCHAR(20) NOT NULL DEFAULT 'expected'
                         CHECK (status IN ('expected', 'received', 'delayed', 'cancelled')),
    linked_transaction_id TEXT,
    reference            VARCHAR(100),
    source_ref           TEXT,
    last_updated         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    notes                TEXT,
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE SET NULL,
    FOREIGN KEY (linked_transaction_id) REFERENCES cash_transaction(transaction_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS vendor (
    vendor_id            TEXT PRIMARY KEY,
    name                 VARCHAR(150) NOT NULL UNIQUE,
    trade                VARCHAR(80) DEFAULT '',
    contact_details      TEXT DEFAULT '{}',
    status               VARCHAR(20) NOT NULL DEFAULT 'active'
                         CHECK (status IN ('active', 'on_hold', 'inactive'))
);

CREATE TABLE IF NOT EXISTS payment_obligation (
    obligation_id        TEXT PRIMARY KEY,
    project_id           TEXT NOT NULL,
    vendor_id            TEXT,
    milestone_id         TEXT,
    invoice_reference    VARCHAR(100) UNIQUE,
    description          TEXT DEFAULT '',
    amount               NUMERIC(18,2) NOT NULL CHECK (amount > 0),
    currency             CHAR(3) NOT NULL DEFAULT 'INR',
    due_date             DATE NOT NULL,
    priority             VARCHAR(20) NOT NULL DEFAULT 'high'
                         CHECK (priority IN ('critical', 'high', 'medium', 'low')),
    obligation_status    VARCHAR(20) NOT NULL DEFAULT 'approved'
                         CHECK (obligation_status IN ('draft', 'approved', 'partially_paid', 'paid', 'deferred', 'cancelled')),
    is_mandatory         INTEGER NOT NULL DEFAULT 1 CHECK (is_mandatory IN (0, 1)),
    is_locked            INTEGER NOT NULL DEFAULT 0 CHECK (is_locked IN (0, 1)),
    included_in_milestone_cost INTEGER NOT NULL DEFAULT 0 CHECK (included_in_milestone_cost IN (0, 1)),
    late_penalty_daily   NUMERIC(18,2) NOT NULL DEFAULT 0 CHECK (late_penalty_daily >= 0),
    source_ref           TEXT,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE CASCADE,
    FOREIGN KEY (vendor_id) REFERENCES vendor(vendor_id) ON DELETE SET NULL,
    FOREIGN KEY (milestone_id) REFERENCES project_milestone(milestone_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS payment_transaction (
    payment_id           TEXT PRIMARY KEY,
    obligation_id        TEXT,
    transaction_id       TEXT NOT NULL,
    amount               NUMERIC(18,2) NOT NULL CHECK (amount > 0),
    paid_at              TEXT NOT NULL,
    approval_id          TEXT,
    exception_reason     TEXT,
    FOREIGN KEY (obligation_id) REFERENCES payment_obligation(obligation_id) ON DELETE RESTRICT,
    FOREIGN KEY (transaction_id) REFERENCES cash_transaction(transaction_id) ON DELETE RESTRICT
);

CREATE TABLE IF NOT EXISTS site_financial_commitment (
    commitment_id        TEXT PRIMARY KEY,
    project_id           TEXT NOT NULL,
    commitment_type      VARCHAR(40) NOT NULL
                         CHECK (commitment_type IN (
                             'site_preservation', 'security_safety', 'suspension_cost',
                             'demobilization', 'remobilization', 'statutory_fee', 'retention', 'lease_overhead'
                         )),
    description          TEXT DEFAULT '',
    amount               NUMERIC(18,2) NOT NULL CHECK (amount >= 0),
    currency             CHAR(3) NOT NULL DEFAULT 'INR',
    frequency            VARCHAR(20) NOT NULL DEFAULT 'daily'
                         CHECK (frequency IN ('daily', 'one_time', 'monthly')),
    start_date           DATE NOT NULL,
    end_date             DATE NOT NULL,
    is_mandatory         INTEGER NOT NULL DEFAULT 1 CHECK (is_mandatory IN (0, 1)),
    source_ref           TEXT,
    CHECK (end_date >= start_date),
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE CASCADE
);

-- ============================================================================
-- C. RESOURCES AND OPTIMIZATION TABLES
-- ============================================================================

CREATE TABLE IF NOT EXISTS resource_capacity (
    capacity_id          TEXT PRIMARY KEY,
    resource_type_id     TEXT NOT NULL,
    available_date       DATE NOT NULL,
    capacity             NUMERIC(12,2) NOT NULL CHECK (capacity >= 0),
    location             VARCHAR(100) NOT NULL DEFAULT 'PORTFOLIO',
    UNIQUE (resource_type_id, available_date, location),
    FOREIGN KEY (resource_type_id) REFERENCES resource_type(resource_type_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS optimization_run (
    run_id               TEXT PRIMARY KEY,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    planning_date        DATE NOT NULL,
    horizon_days         INTEGER NOT NULL CHECK (horizon_days >= 1 AND horizon_days <= 365),
    model_version        VARCHAR(30) NOT NULL,
    solver_name          VARCHAR(30) NOT NULL,
    solver_version       VARCHAR(50),
    scenario_policy      VARCHAR(60) NOT NULL DEFAULT 'conservative_feasibility_base_plan',
    objective_profile    VARCHAR(60) NOT NULL DEFAULT 'maximum_handovers_then_earliest',
    minimum_cash_reserve NUMERIC(18,2) NOT NULL DEFAULT 0,
    is_what_if           INTEGER NOT NULL DEFAULT 0 CHECK (is_what_if IN (0, 1)),
    baseline_run_id      TEXT,
    status               VARCHAR(30) NOT NULL
                         CHECK (status IN ('queued', 'running', 'optimal', 'feasible', 'infeasible', 'time_limit', 'unbounded', 'validation_failed', 'error')),
    objective_value      NUMERIC(18,4),
    handover_count       INTEGER,
    handover_day_sum     INTEGER,
    disruption_cost      NUMERIC(18,2),
    risk_score           NUMERIC(18,4),
    optimality_gap       NUMERIC(10,6),
    runtime_seconds      NUMERIC(12,3),
    validation_passed    INTEGER NOT NULL DEFAULT 0 CHECK (validation_passed IN (0, 1)),
    input_snapshot_json  TEXT, -- Frozen immutable snapshot for exact reproducibility
    request_json         TEXT, -- Original request parameters & what-if modifications
    diagnostics_json     TEXT, -- Feasibility checks, bottlenecks, infeasibility diagnostics
    FOREIGN KEY (baseline_run_id) REFERENCES optimization_run(run_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS optimization_scenario (
    scenario_id          TEXT PRIMARY KEY,
    run_id               TEXT NOT NULL,
    scenario_name        VARCHAR(50) NOT NULL
                         CHECK (scenario_name IN ('conservative', 'base', 'optimistic', 'custom')),
    probability          NUMERIC(5,4) NOT NULL CHECK (probability >= 0 AND probability <= 1),
    assumptions          TEXT NOT NULL DEFAULT '{}',
    projected_handovers  INTEGER,
    earliest_handover_day INTEGER,
    total_planned_spend  NUMERIC(18,2),
    lowest_cash_balance  NUMERIC(18,2),
    funding_gap          NUMERIC(18,2),
    status               VARCHAR(30) DEFAULT 'calculated',
    daily_cash_json      TEXT, -- Serialized daily cash timeline array
    FOREIGN KEY (run_id) REFERENCES optimization_run(run_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS recommendation (
    recommendation_id    TEXT PRIMARY KEY,
    run_id               TEXT NOT NULL,
    scenario_id          TEXT,
    status               VARCHAR(20) NOT NULL DEFAULT 'pending_approval'
                         CHECK (status IN ('pending_approval', 'approved', 'rejected', 'superseded', 'simulation')),
    summary              TEXT NOT NULL DEFAULT '{}',
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (run_id) REFERENCES optimization_run(run_id) ON DELETE CASCADE,
    FOREIGN KEY (scenario_id) REFERENCES optimization_scenario(scenario_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS recommended_allocation (
    allocation_id        TEXT PRIMARY KEY,
    recommendation_id    TEXT NOT NULL,
    project_id           TEXT NOT NULL,
    milestone_id         TEXT,
    allocation_date      DATE NOT NULL,
    day_index            INTEGER NOT NULL CHECK (day_index >= 1),
    amount               NUMERIC(18,2) NOT NULL CHECK (amount >= 0),
    allocation_type      VARCHAR(30) NOT NULL DEFAULT 'milestone_spend'
                         CHECK (allocation_type IN ('milestone_spend', 'site_preservation', 'mandatory_obligation', 'fixed_start', 'override')),
    rationale            TEXT DEFAULT '',
    FOREIGN KEY (recommendation_id) REFERENCES recommendation(recommendation_id) ON DELETE CASCADE,
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE CASCADE,
    FOREIGN KEY (milestone_id) REFERENCES project_milestone(milestone_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS schedule_plan (
    schedule_id          TEXT PRIMARY KEY,
    recommendation_id    TEXT NOT NULL,
    project_id           TEXT NOT NULL,
    milestone_id         TEXT NOT NULL,
    planned_start        DATE,
    planned_finish       DATE,
    planned_start_day    INTEGER,
    planned_finish_day   INTEGER,
    planned_status       VARCHAR(20) NOT NULL
                         CHECK (planned_status IN ('completed', 'in_progress', 'scheduled', 'deferred', 'blocked')),
    FOREIGN KEY (recommendation_id) REFERENCES recommendation(recommendation_id) ON DELETE CASCADE,
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE CASCADE,
    FOREIGN KEY (milestone_id) REFERENCES project_milestone(milestone_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS decision_override (
    override_id          TEXT PRIMARY KEY,
    recommendation_id    TEXT NOT NULL,
    project_id           TEXT,
    override_type        VARCHAR(40) NOT NULL,
    old_value            TEXT,
    new_value            TEXT,
    reason               TEXT NOT NULL CHECK (length(trim(reason)) > 0),
    approved_by          TEXT NOT NULL,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (recommendation_id) REFERENCES recommendation(recommendation_id) ON DELETE CASCADE,
    FOREIGN KEY (project_id) REFERENCES project(project_id) ON DELETE SET NULL
);

CREATE TABLE IF NOT EXISTS approval (
    approval_id          TEXT PRIMARY KEY,
    recommendation_id    TEXT NOT NULL,
    decision             VARCHAR(20) NOT NULL CHECK (decision IN ('approved', 'rejected')),
    approved_by          TEXT NOT NULL,
    decision_at          TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    comments             TEXT DEFAULT '',
    FOREIGN KEY (recommendation_id) REFERENCES recommendation(recommendation_id) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS audit_log (
    audit_id             TEXT PRIMARY KEY,
    entity_type          VARCHAR(50) NOT NULL,
    entity_id            TEXT NOT NULL,
    action               VARCHAR(30) NOT NULL,
    old_value            TEXT,
    new_value            TEXT,
    actor_id             TEXT NOT NULL DEFAULT 'system',
    reason               TEXT,
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

CREATE TABLE IF NOT EXISTS import_batch (
    batch_id             TEXT PRIMARY KEY,
    import_type          VARCHAR(40) NOT NULL,
    filename             VARCHAR(255) NOT NULL,
    total_rows           INTEGER NOT NULL DEFAULT 0,
    imported_rows        INTEGER NOT NULL DEFAULT 0,
    error_rows           INTEGER NOT NULL DEFAULT 0,
    errors_json          TEXT DEFAULT '[]',
    uploaded_by          TEXT NOT NULL DEFAULT 'user',
    created_at           TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- ============================================================================
-- INDEXES (Section 5.3)
-- ============================================================================

CREATE INDEX IF NOT EXISTS idx_milestone_project ON project_milestone(project_id);
CREATE INDEX IF NOT EXISTS idx_dependency_pred ON milestone_dependency(predecessor_id);
CREATE INDEX IF NOT EXISTS idx_dependency_succ ON milestone_dependency(successor_id);
CREATE INDEX IF NOT EXISTS idx_milestone_cost_ms ON milestone_cost(milestone_id);
CREATE INDEX IF NOT EXISTS idx_milestone_res_ms ON milestone_resource(milestone_id);
CREATE INDEX IF NOT EXISTS idx_handover_req_project ON handover_requirement(project_id);
CREATE INDEX IF NOT EXISTS idx_handover_check_req ON handover_check(requirement_id);
CREATE INDEX IF NOT EXISTS idx_progress_project ON progress_update(project_id, reported_at);
CREATE INDEX IF NOT EXISTS idx_cash_snapshot_acc ON cash_snapshot(account_id, as_of);
CREATE INDEX IF NOT EXISTS idx_cash_tx_date ON cash_transaction(transaction_date);
CREATE INDEX IF NOT EXISTS idx_cash_tx_account ON cash_transaction(account_id);
CREATE INDEX IF NOT EXISTS idx_receipt_date ON cash_receipt_forecast(expected_date);
CREATE INDEX IF NOT EXISTS idx_receipt_project ON cash_receipt_forecast(project_id);
CREATE INDEX IF NOT EXISTS idx_obligation_due ON payment_obligation(due_date);
CREATE INDEX IF NOT EXISTS idx_obligation_project ON payment_obligation(project_id);
CREATE INDEX IF NOT EXISTS idx_payment_tx_obl ON payment_transaction(obligation_id);
CREATE INDEX IF NOT EXISTS idx_commitment_project ON site_financial_commitment(project_id);
CREATE INDEX IF NOT EXISTS idx_resource_cap_lookup ON resource_capacity(resource_type_id, available_date);
CREATE INDEX IF NOT EXISTS idx_opt_run_created ON optimization_run(created_at DESC);
CREATE INDEX IF NOT EXISTS idx_opt_scenario_run ON optimization_scenario(run_id);
CREATE INDEX IF NOT EXISTS idx_rec_run ON recommendation(run_id);
CREATE INDEX IF NOT EXISTS idx_rec_status ON recommendation(status);
CREATE INDEX IF NOT EXISTS idx_rec_alloc_rec ON recommended_allocation(recommendation_id);
CREATE INDEX IF NOT EXISTS idx_rec_alloc_proj_date ON recommended_allocation(project_id, allocation_date);
CREATE INDEX IF NOT EXISTS idx_sched_plan_rec ON schedule_plan(recommendation_id);
CREATE INDEX IF NOT EXISTS idx_audit_entity ON audit_log(entity_type, entity_id);
CREATE INDEX IF NOT EXISTS idx_audit_created ON audit_log(created_at DESC);

-- ============================================================================
-- INTEGRITY & GOVERNANCE TRIGGERS (Sections 5.3 & 18)
-- ============================================================================

-- Prevent silent modification or deletion of approval records
CREATE TRIGGER IF NOT EXISTS trg_approval_immutable_update
BEFORE UPDATE ON approval
BEGIN
    SELECT RAISE(ABORT, 'Approval records are immutable and cannot be modified.');
END;

CREATE TRIGGER IF NOT EXISTS trg_approval_immutable_delete
BEFORE DELETE ON approval
BEGIN
    SELECT RAISE(ABORT, 'Approval records are immutable and cannot be deleted.');
END;

-- Prevent silent modification or deletion of audit logs
CREATE TRIGGER IF NOT EXISTS trg_audit_immutable_update
BEFORE UPDATE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'Audit log records are immutable.');
END;

CREATE TRIGGER IF NOT EXISTS trg_audit_immutable_delete
BEFORE DELETE ON audit_log
BEGIN
    SELECT RAISE(ABORT, 'Audit log records cannot be deleted.');
END;

-- Ensure dependencies only link milestones within the same project
CREATE TRIGGER IF NOT EXISTS trg_dependency_same_project
BEFORE INSERT ON milestone_dependency
WHEN (
    (SELECT project_id FROM project_milestone WHERE milestone_id = NEW.predecessor_id)
    <>
    (SELECT project_id FROM project_milestone WHERE milestone_id = NEW.successor_id)
)
BEGIN
    SELECT RAISE(ABORT, 'Milestone dependency must link milestones within the same project.');
END;

-- Prevent marking a project handed_over while mandatory handover checks are unverified
CREATE TRIGGER IF NOT EXISTS trg_project_handover_gate
BEFORE UPDATE OF status ON project
WHEN NEW.status = 'handed_over'
AND EXISTS (
    SELECT 1
    FROM handover_requirement hr
    LEFT JOIN handover_check hc ON hc.requirement_id = hr.requirement_id
    WHERE hr.project_id = NEW.project_id
      AND hr.is_mandatory = 1
      AND COALESCE(hc.status, 'pending') NOT IN ('verified', 'waived')
)
BEGIN
    SELECT RAISE(ABORT, 'Cannot mark project handed_over while mandatory handover requirements remain incomplete.');
END;
