"""Pydantic v2 schemas for MSCCOE REST APIs."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator


# ---------------------------------------------------------------------------
# Projects & Milestones
# ---------------------------------------------------------------------------

class ProjectCreate(BaseModel):
    project_code: str = Field(..., min_length=2, max_length=30)
    name: str = Field(..., min_length=2, max_length=150)
    location: str = ""
    status: Literal["planning", "active", "paused", "handover_ready", "handed_over", "cancelled"] = "active"
    target_handover_date: Optional[date] = None
    priority_rank: int = Field(100, ge=1)
    is_locked: bool = False
    pause_allowed: bool = True
    interruption_cost: Decimal = Field(Decimal("0.00"), ge=0)
    general_site_cost: Decimal = Field(Decimal("0.00"), ge=0)
    approval_overhead: Decimal = Field(Decimal("0.00"), ge=0)
    delay_penalty_daily: Decimal = Field(Decimal("0.00"), ge=0)
    currency: str = Field("INR", min_length=3, max_length=3)
    owner_name: Optional[str] = None
    source_ref: Optional[str] = None


class ProjectUpdate(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=150)
    location: Optional[str] = None
    status: Optional[Literal["planning", "active", "paused", "handover_ready", "handed_over", "cancelled"]] = None
    target_handover_date: Optional[date] = None
    priority_rank: Optional[int] = Field(None, ge=1)
    is_locked: Optional[bool] = None
    pause_allowed: Optional[bool] = None
    interruption_cost: Optional[Decimal] = Field(None, ge=0)
    general_site_cost: Optional[Decimal] = Field(None, ge=0)
    approval_overhead: Optional[Decimal] = Field(None, ge=0)
    delay_penalty_daily: Optional[Decimal] = Field(None, ge=0)
    owner_name: Optional[str] = None


class MilestoneCreate(BaseModel):
    code: str = Field(..., min_length=1, max_length=40)
    name: str = Field(..., min_length=2, max_length=150)
    category: str = "construction"
    duration_days: int = Field(..., ge=0)
    remaining_duration_days: Optional[int] = Field(None, ge=0)
    is_mandatory: bool = True
    status: Literal["not_started", "in_progress", "completed", "suspended", "blocked"] = "not_started"
    actual_progress: Decimal = Field(Decimal("0.00"), ge=0, le=100)
    financial_progress: Decimal = Field(Decimal("0.00"), ge=0, le=100)
    estimated_remaining_cost: Decimal = Field(Decimal("0.00"), ge=0)
    fixed_start_cost: Decimal = Field(Decimal("0.00"), ge=0)
    planned_start: Optional[date] = None
    actual_start: Optional[date] = None
    actual_finish: Optional[date] = None
    locked_start_date: Optional[date] = None
    is_verified: bool = False
    source_ref: Optional[str] = None


class MilestoneUpdate(BaseModel):
    name: Optional[str] = None
    category: Optional[str] = None
    duration_days: Optional[int] = Field(None, ge=0)
    remaining_duration_days: Optional[int] = Field(None, ge=0)
    is_mandatory: Optional[bool] = None
    status: Optional[Literal["not_started", "in_progress", "completed", "suspended", "blocked"]] = None
    actual_progress: Optional[Decimal] = Field(None, ge=0, le=100)
    financial_progress: Optional[Decimal] = Field(None, ge=0, le=100)
    estimated_remaining_cost: Optional[Decimal] = Field(None, ge=0)
    fixed_start_cost: Optional[Decimal] = Field(None, ge=0)
    planned_start: Optional[date] = None
    actual_start: Optional[date] = None
    actual_finish: Optional[date] = None
    locked_start_date: Optional[date] = None
    is_verified: Optional[bool] = None
    verified_by: Optional[str] = None
    evidence_uri: Optional[str] = None


class DependencyCreate(BaseModel):
    predecessor_id: str
    dependency_type: Literal["FS", "SS", "FF", "SF"] = "FS"
    lag_days: int = Field(0, ge=0)


class ProgressUpdateCreate(BaseModel):
    milestone_id: Optional[str] = None
    physical_progress: Decimal = Field(..., ge=0, le=100)
    financial_progress: Decimal = Field(..., ge=0, le=100)
    reported_by: str = "site_engineer"
    verification_status: Literal["pending", "verified", "disputed"] = "verified"
    evidence_uri: Optional[str] = None
    notes: str = ""


class HandoverCheckUpdate(BaseModel):
    status: Literal["pending", "in_progress", "verified", "rejected", "waived"]
    verified_by: Optional[str] = None
    evidence_uri: Optional[str] = None
    notes: Optional[str] = None


# ---------------------------------------------------------------------------
# Finance
# ---------------------------------------------------------------------------

class CashSnapshotCreate(BaseModel):
    account_id: str
    balance: Decimal
    available_balance: Decimal
    earmarked_balance: Decimal = Field(Decimal("0.00"), ge=0)
    as_of: Optional[str] = None
    source_ref: Optional[str] = None


class CashTransactionImportItem(BaseModel):
    account_id: str
    project_id: Optional[str] = None
    transaction_type: Literal["inflow", "outflow", "transfer_in", "transfer_out", "opening"]
    amount: Decimal = Field(..., ge=0)
    transaction_date: date
    reference: str = Field(..., min_length=1, max_length=100)
    description: str = ""
    source: str = "bank_import"


class ReceiptCreate(BaseModel):
    project_id: Optional[str] = None
    payer_name: str = ""
    expected_date: date
    amount: Decimal = Field(..., gt=0)
    currency: str = Field("INR", min_length=3, max_length=3)
    probability: Decimal = Field(Decimal("0.8000"), ge=0, le=1)
    confidence_class: Literal["received", "confirmed", "high", "medium", "low"] = "high"
    status: Literal["expected", "received", "delayed", "cancelled"] = "expected"
    reference: Optional[str] = None
    notes: Optional[str] = None


class ReceiptUpdate(BaseModel):
    expected_date: Optional[date] = None
    amount: Optional[Decimal] = Field(None, gt=0)
    probability: Optional[Decimal] = Field(None, ge=0, le=1)
    confidence_class: Optional[Literal["received", "confirmed", "high", "medium", "low"]] = None
    status: Optional[Literal["expected", "received", "delayed", "cancelled"]] = None
    notes: Optional[str] = None


class ObligationCreate(BaseModel):
    project_id: str
    vendor_id: Optional[str] = None
    milestone_id: Optional[str] = None
    invoice_reference: Optional[str] = None
    description: str = ""
    amount: Decimal = Field(..., gt=0)
    currency: str = Field("INR", min_length=3, max_length=3)
    due_date: date
    priority: Literal["critical", "high", "medium", "low"] = "high"
    is_mandatory: bool = True
    is_locked: bool = False
    included_in_milestone_cost: bool = False
    late_penalty_daily: Decimal = Field(Decimal("0.00"), ge=0)


class PaymentCreate(BaseModel):
    account_id: str
    obligation_id: Optional[str] = None
    project_id: Optional[str] = None
    amount: Decimal = Field(..., gt=0)
    transaction_date: date
    reference: str = Field(..., min_length=1, max_length=100)
    description: str = ""
    exception_reason: Optional[str] = None
    approved_by: str = "management"


# ---------------------------------------------------------------------------
# Optimization & What-If
# ---------------------------------------------------------------------------

class OptimizationRunRequest(BaseModel):
    horizon_days: int = Field(90, ge=7, le=180)
    planning_date: date = Field(default_factory=lambda: date(2026, 12, 24))
    scenario_policy: Literal[
        "conservative_feasibility_base_plan",
        "conservative_only",
        "base_only",
        "optimistic_only",
        "all_scenarios",
    ] = "conservative_feasibility_base_plan"
    minimum_cash_reserve: Decimal = Field(Decimal("5000000.00"), ge=0)
    objective_profile: Literal[
        "maximum_handovers_then_earliest",
        "priority_weighted_handovers",
    ] = "maximum_handovers_then_earliest"
    include_resource_constraints: bool = True
    include_site_preservation: bool = True
    include_schedule_continuity: bool = True
    solver_time_limit_seconds: Optional[int] = Field(None, ge=5, le=600)


class WhatIfModification(BaseModel):
    """Supported counterfactual changes (Section 13.3)."""
    label: str = "What-if simulation"
    minimum_cash_reserve: Optional[Decimal] = Field(None, ge=0)
    opening_cash_delta: Decimal = Field(Decimal("0.00"))
    cost_escalation_pct: Decimal = Field(Decimal("0.00"), ge=-50, le=300)
    project_cost_escalation_pct: dict[str, Decimal] = Field(default_factory=dict)
    fixed_funding_caps: dict[str, Decimal] = Field(default_factory=dict)
    min_funding_floors: dict[str, Decimal] = Field(default_factory=dict)
    forced_handover_projects: list[str] = Field(default_factory=list)
    paused_projects: list[str] = Field(default_factory=list)
    locked_projects: list[str] = Field(default_factory=list)
    transfer_from_project: Optional[str] = None
    transfer_to_project: Optional[str] = None
    transfer_amount: Optional[Decimal] = Field(None, ge=0)
    delayed_receipts: dict[str, int] = Field(default_factory=dict)  # receipt_id -> delay_days
    cancelled_receipt_ids: list[str] = Field(default_factory=list)
    resource_capacity_scale: dict[str, Decimal] = Field(default_factory=dict)  # resource_type_id or name -> multiplier
    scenario_override: Optional[Literal["conservative", "base", "optimistic"]] = None
    horizon_days: Optional[int] = Field(None, ge=7, le=180)
    locked_milestone_starts: dict[str, int] = Field(default_factory=dict)  # milestone_id -> day_index


class ApprovalDecisionRequest(BaseModel):
    approved_by: str = Field(..., min_length=2, max_length=100)
    comments: str = ""


class OverrideRequest(BaseModel):
    project_id: Optional[str] = None
    override_type: str = Field(..., min_length=2, max_length=40)
    old_value: Optional[dict[str, Any]] = None
    new_value: dict[str, Any]
    reason: str = Field(..., min_length=3, max_length=1000)
    approved_by: str = Field(..., min_length=2, max_length=100)

    @field_validator("reason")
    @classmethod
    def reason_not_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Override reason must not be blank.")
        return v.strip()


class ResourceCapacityUpdate(BaseModel):
    resource_type_id: str
    start_date: date
    end_date: date
    capacity: Decimal = Field(..., ge=0)
    location: str = "PORTFOLIO"
