

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from src.domain.merchant_text import MAX_MERCHANT_LENGTH, validated_merchant

GroupStatus = Literal["resolved", "needs_choice", "held"]
OperationKind = Literal["create", "update", "unchanged", "delete"]
HeldReason = Literal["owner_confirmation_required", "shared_ledger_not_shown"]
SkippedReason = Literal["detail_deleted", "detail_out_of_scope"]
Scope = Literal["shared", "personal"]
NearDecision = Literal["same", "different"]


OPERATION_ID = r"^nlop_[A-Za-z0-9_-]{22}$"
GROUP_REF = r"^nlgr_[A-Za-z0-9_-]{22}$"
DELETES_FINGERPRINT = r"^[0-9a-f]{32}$"
EFFECT_FINGERPRINT = r"^[0-9a-f]{64}$"

IDEMPOTENCY_KEY = r"^[A-Za-z0-9_-]{16,64}$"

MAX_CHANGES_PER_PATCH = 500
MAX_LINE_NUMBER = 20_000
MAX_DETAIL_ID = 2**62


class _Model(BaseModel):
    model_config = ConfigDict(extra="forbid")


class NlReconciliationStatement(_Model):
    payment_month: str
    card_label: str
    currency: str
    line_count: int
    signed_total: int


class NlReconciliationExcluded(_Model):

    manual: int
    advance: int
    other_card: int
    other_currency: int

    other_statement: int


class NlReconciliationTarget(_Model):
    window_from: str
    window_to: str

    confirmed: bool

    deletes_fingerprint: str
    excluded: NlReconciliationExcluded


class NlReconciliationLine(_Model):
    line: int
    merchant: str
    note: str


class NlReconciliationExisting(_Model):
    detail_id: int
    usage_date: str
    amount: int
    merchant: str
    category: str | None
    scope: str | None
    is_edited: bool
    origin: str


class NlReconciliationAfter(_Model):

    merchant: str
    scope: str | None


class NlReconciliationOperation(_Model):
    operation_id: str
    kind: OperationKind
    line: int | None
    detail_id: int | None
    changes: list[str]

    included: bool

    cancellable: bool

    after: NlReconciliationAfter | None

    editable: list[str]

    protected: list[str]

    withheld: list[str]


class NlReconciliationGroup(_Model):

    group_ref: str
    group_no: int
    usage_day: str
    signed_amount: int
    lines: list[NlReconciliationLine]
    existing: list[NlReconciliationExisting]
    keep: int
    create: int
    delete: int
    status: GroupStatus
    hold_reasons: list[str]
    operations: list[NlReconciliationOperation]


class NlReconciliationNearCandidate(_Model):
    line: int
    detail_id: int
    day_diff: int

    decision: NearDecision | None


class NlReconciliationHeldLine(_Model):

    line: int
    usage_day: str
    signed_amount: int
    merchant: str
    reason: HeldReason


class NlReconciliationSkippedLine(_Model):


    line: int
    usage_day: str
    signed_amount: int
    merchant: str
    reason: SkippedReason


class NlReconciliationUnseen(_Model):


    rows: int


class NlReconciliationSummary(_Model):
    csv_count: int
    csv_signed_total: int
    existing_count: int
    existing_display_total: int
    create: int
    update: int
    unchanged: int
    delete: int

    cancelled: int

    withheld: int

    skipped: int
    needs_choice_groups: int
    held_groups: int

    planned_count: int
    planned_display_total: int


class PlanView(_Model):
    plan_id: str
    preview_version: int
    rule_version: str
    expires_at: str
    statement: NlReconciliationStatement
    target: NlReconciliationTarget
    applicable: bool
    blocked_reasons: list[str]
    groups: list[NlReconciliationGroup]
    near_candidates: list[NlReconciliationNearCandidate]
    held_lines: list[NlReconciliationHeldLine]
    skipped_lines: list[NlReconciliationSkippedLine]
    hidden: NlReconciliationUnseen
    shared_not_shown: NlReconciliationUnseen
    summary: NlReconciliationSummary

    effect_fingerprint: str


class NlReconciliationResultCounts(_Model):

    created: int
    updated: int

    unchanged: int
    deleted: int


class NlReconciliationResultExceptions(_Model):


    updates_declined: int

    deletes_kept: int

    deletes_withheld: int

    merchants_kept: int

    lines_skipped: int


class NlReconciliationResult(_Model):

    plan_id: str
    applied_at: str
    payment_month: str

    statement_version: int
    counts: NlReconciliationResultCounts
    exceptions: NlReconciliationResultExceptions

    complete: bool


class _Request(BaseModel):


    model_config = ConfigDict(extra="forbid", strict=True)


class PlanAfterChange(_Request):

    merchant: str | None = Field(default=None, min_length=1, max_length=MAX_MERCHANT_LENGTH)
    scope: Scope | None = None

    @field_validator("merchant", mode="before")
    @classmethod
    def validate_merchant(cls, value):

        return None if value is None else validated_merchant(value)


class PlanOperationChange(_Request):
    operation_id: str = Field(pattern=OPERATION_ID)
    included: bool | None = None
    after: PlanAfterChange | None = None


class PlanPair(_Request):
    line: int = Field(ge=1, le=MAX_LINE_NUMBER)
    detail_id: int = Field(ge=1, le=MAX_DETAIL_ID)


class PlanPairing(_Request):
    group_ref: str = Field(pattern=GROUP_REF)

    pairs: list[PlanPair] = Field(max_length=MAX_CHANGES_PER_PATCH)


class PlanNearDecision(_Request):
    line: int = Field(ge=1, le=MAX_LINE_NUMBER)
    detail_id: int = Field(ge=1, le=MAX_DETAIL_ID)

    decision: NearDecision | None


class PlanTargetChange(_Request):

    confirmed: bool
    deletes_fingerprint: str | None = Field(default=None, pattern=DELETES_FINGERPRINT)


class PlanChange(_Request):
    expected_preview_version: int = Field(ge=1, le=2**31 - 1)
    operations: list[PlanOperationChange] = Field(default_factory=list, max_length=MAX_CHANGES_PER_PATCH)
    pairings: list[PlanPairing] = Field(default_factory=list, max_length=MAX_CHANGES_PER_PATCH)
    near_decisions: list[PlanNearDecision] = Field(default_factory=list, max_length=MAX_CHANGES_PER_PATCH)
    target: PlanTargetChange | None = None
    reset: bool = False


class PlanApplication(_Request):


    expected_preview_version: int = Field(ge=1, le=2**31 - 1)
    idempotency_key: str = Field(pattern=IDEMPOTENCY_KEY)

    effect_fingerprint: str = Field(pattern=EFFECT_FINGERPRINT)
