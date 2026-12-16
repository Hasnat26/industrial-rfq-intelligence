"""Pydantic API contracts for the procurement SaaS MVP."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class UserRegister(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=8, max_length=256)


class UserRead(BaseModel):
    id: int
    email: str

    model_config = {"from_attributes": True}


class LoginRequest(BaseModel):
    email: str = Field(min_length=3, max_length=320)
    password: str = Field(min_length=1, max_length=256)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserRead


class OrganizationMembershipRead(BaseModel):
    organization_id: int
    name: str
    role: str


class CurrentUserRead(BaseModel):
    id: int
    email: str
    organizations: list[OrganizationMembershipRead]


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class OrganizationRead(OrganizationCreate):
    id: int

    model_config = {"from_attributes": True}


class ProjectCreate(BaseModel):
    organization_id: int
    name: str = Field(min_length=1, max_length=200)
    code: str | None = Field(default=None, max_length=100)


class ProjectRead(ProjectCreate):
    id: int

    model_config = {"from_attributes": True}


class RequirementCreate(BaseModel):
    tag: str = Field(min_length=1, max_length=100)
    parameter: str = Field(min_length=1, max_length=200)
    required_value: str = Field(min_length=1, max_length=250)
    requirement_type: str = "MANDATORY"
    acceptance_rule: str | None = Field(default=None, max_length=500)


class OfferCreate(BaseModel):
    vendor_name: str = Field(min_length=1, max_length=200)
    manufacturer: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=200)
    part_number: str | None = Field(default=None, max_length=200)
    technical_revision: str = Field(default="R1", min_length=1, max_length=50)
    price: str | None = None
    currency: str | None = None
    lead_time: str | None = None
    warranty: str | None = None
    source_text: str | None = None


class PackageCreate(BaseModel):
    project_id: int
    name: str = Field(min_length=1, max_length=250)
    category: str = Field(min_length=1, max_length=100)
    mode: str = "STANDARD"
    requirements: list[RequirementCreate] = Field(default_factory=list)
    owner_need: str | None = Field(default=None, min_length=1, max_length=2000)
    owner_rfq_workflow: bool = False


class PackageRead(BaseModel):
    id: int
    project_id: int
    name: str
    category: str
    mode: str
    technical_bid_locked: bool
    commercial_evaluation_open: bool
    owner_rfq_workflow: bool
    owner_rfq_locked: bool

    model_config = {"from_attributes": True}


class PackageWorkflowResponse(BaseModel):
    package_id: int
    mode: str
    technical_bid_locked: bool
    commercial_evaluation_open: bool
    offer_count: int
    technical_status_counts: dict[str, int]
    open_deviation_count: int
    open_clarification_count: int


class TechnicalStatusUpdate(BaseModel):
    status: str = Field(min_length=1, max_length=40)


class RfqRevisionCreate(BaseModel):
    reason: str = Field(min_length=1, max_length=500)
    requirements: list[RequirementCreate] = Field(min_length=1)


class RfqRevisionRead(BaseModel):
    id: int
    package_id: int
    revision: str
    status: str
    reason: str | None
    created_by_user_id: int | None
    created_at: datetime

    model_config = {"from_attributes": True}


class OfferRevisionCreate(BaseModel):
    technical_revision: str = Field(min_length=1, max_length=50)
    source_text: str | None = None


class CommercialStatusUpdate(BaseModel):
    status: str = Field(min_length=1, max_length=30)


class CommercialComparisonRow(BaseModel):
    offer_id: int
    vendor: str
    technical_revision: str
    technical_status: str
    commercial_status: str
    price: str | None
    currency: str | None
    lead_time: str | None
    warranty: str | None


class CommercialComparisonResponse(BaseModel):
    package_id: int
    commercial_open: bool
    rows: list[CommercialComparisonRow]


class OfferRead(BaseModel):
    id: int
    package_id: int
    parent_offer_id: int | None
    vendor_name: str
    manufacturer: str | None
    model: str | None
    part_number: str | None
    technical_revision: str
    technical_status: str
    commercial_status: str
    price: str | None
    currency: str | None
    lead_time: str | None
    warranty: str | None

    model_config = {"from_attributes": True}


class ComparisonRow(BaseModel):
    vendor: str
    parameter: str
    required: str
    offered: str | None
    status: str


class ComparisonResponse(BaseModel):
    package_id: int
    technical_locked: bool
    commercial_open: bool
    rows: list[ComparisonRow]


class TechnicalEvaluationRow(BaseModel):
    offer_id: int
    technical_revision: str
    rfq_revision_id: int
    requirement_id: int
    rfq_revision: str
    requirement: str
    vendor: str
    parameter: str
    required: str
    offered: str | None
    status: str
    gap_type: str | None
    evidence: str
    claim_status: str


class TechnicalEvaluationResponse(BaseModel):
    package_id: int
    rfq_revision_id: int
    rfq_revision: str
    rows: list[TechnicalEvaluationRow]


class DecisionSupportVendorRead(BaseModel):
    vendor: str
    technical_score: float
    evidence_coverage_pct: float
    requirements_checked: int
    compliant_count: int
    deviation_count: int
    major_deviation_count: int
    minor_deviation_count: int
    conflict_count: int
    missing_evidence_count: int
    weighted_requirements: float
    weighted_points: float


class DecisionSupportRowRead(BaseModel):
    requirement: str
    vendor: str
    parameter: str
    required: str
    offered: str
    status: str
    severity: str
    evidence: str
    claim_status: str
    weight: float
    score_factor: float


class DecisionSupportResponse(BaseModel):
    package_id: int
    requirements_checked: int
    vendors_checked: int
    vendors: list[DecisionSupportVendorRead]
    rows: list[DecisionSupportRowRead]
    formula: dict[str, object]


class EngineeringVendorProfileRead(BaseModel):
    vendor: str
    disposition: str
    rationale: list[str]
    technical_score: float
    evidence_coverage_pct: float
    compliant_count: int
    deviation_count: int
    major_deviation_count: int
    minor_deviation_count: int
    conflict_count: int
    missing_evidence_count: int


class EngineeringDecisionSummaryRead(BaseModel):
    package_id: int
    status: str
    decision_basis: list[str]
    vendor_profiles: list[EngineeringVendorProfileRead]
    review_actions: list[str]


class EvaluationWeightingRead(BaseModel):
    package_id: int
    technical_weight: float
    commercial_weight: float
    locked: bool


class EvaluationWeightingUpdate(BaseModel):
    technical_weight: float = Field(ge=0, le=100)
    commercial_weight: float = Field(ge=0, le=100)


class IntegratedVendorEvaluationRead(BaseModel):
    vendor: str
    technical_score: float
    commercial_score: float
    integrated_score: float
    evidence_coverage_pct: float
    commercial_flags: list[str]
    technical_gate: str
    commercial_gate: str
    disposition: str
    price: float | None
    currency: str
    lead_time_weeks: float | None
    warranty_months: float | None
    weighted_rank: int
    price_rank: str | None
    price_rank_note: str


class IntegratedEvaluationResponse(BaseModel):
    package_id: int
    status: str
    formula: dict[str, object]
    decision_note: str
    vendor_profiles: list[IntegratedVendorEvaluationRead]
    review_actions: list[str]


class ClaimCreate(BaseModel):
    parameter: str = Field(min_length=1, max_length=200)
    value: str = Field(min_length=1, max_length=250)
    evidence: str = ""
    claim_status: str = "UNVERIFIED"
    source_document_id: int | None = Field(default=None, ge=1)
    source_page: int | None = Field(default=None, ge=1)
    source_section: str | None = Field(default=None, max_length=200)
    source_table: str | None = Field(default=None, max_length=100)
    source_cell: str | None = Field(default=None, max_length=100)


class TechnicalDeviationCreate(BaseModel):
    parameter: str = Field(min_length=1, max_length=200)
    severity: str = Field(default="MINOR", min_length=1, max_length=30)
    description: str = Field(min_length=1)
    status: str = Field(default="OPEN", min_length=1, max_length=30)
    resolution: str | None = None


class IssueResolution(BaseModel):
    note: str = Field(min_length=1)


class TechnicalDeviationRead(TechnicalDeviationCreate):
    id: int
    offer_id: int

    model_config = {"from_attributes": True}


class TechnicalClarificationCreate(BaseModel):
    question: str = Field(min_length=1)
    response: str | None = None
    status: str = Field(default="OPEN", min_length=1, max_length=30)


class TechnicalClarificationAnswer(BaseModel):
    response: str = Field(min_length=1)


class TechnicalClarificationRead(TechnicalClarificationCreate):
    id: int
    offer_id: int
    rfq_revision_id: int | None = None
    requirement_id: int | None = None
    gap_type: str | None = None
    evaluated_offered: str | None = None
    evaluation_status: str | None = None
    evaluation_evidence: str | None = None
    resolution: str | None = None

    model_config = {"from_attributes": True}


class TechnicalClarificationGapRead(BaseModel):
    parameter: str
    required: str
    offered: str | None
    status: str
    request: str
    rfq_revision_id: int | None = None
    requirement_id: int | None = None
    gap_type: str | None = None
    evidence: str = ""


class TechnicalClarificationPackageRead(BaseModel):
    offer_id: int
    vendor: str
    technical_revision: str
    clarification_ids: list[int]
    gaps: list[TechnicalClarificationGapRead]
    subject: str
    body: str


class ClaimRead(ClaimCreate):
    id: int
    offer_id: int

    model_config = {"from_attributes": True}


class RfqResponse(BaseModel):
    package_id: int
    title: str
    mode: str
    category: str
    requirements: list[RequirementCreate]
    instructions: list[str]
    owner_rfq_workflow: bool
    owner_rfq_locked: bool
    missing_template_parameters: list[str]


class VendorDocumentPageRead(BaseModel):
    page_number: int
    text: str

    model_config = {"from_attributes": True}


class VendorDocumentRead(BaseModel):
    id: int
    offer_id: int
    filename: str
    content_type: str | None
    document_type: str
    page_count: int
    pages: list[VendorDocumentPageRead] = Field(default_factory=list)

    model_config = {"from_attributes": True}


class EvidenceRow(BaseModel):
    claim_id: int
    offer_id: int
    vendor: str
    technical_revision: str
    field: str
    value: str
    evidence: str
    claim_status: str
    review_required: str
    source: str
    page: int | None
    section: str
    table: str
    cell: str
    source_document_id: int | None
    source_document_filename: str | None


class EvidenceResponse(BaseModel):
    package_id: int
    rows: list[EvidenceRow]


class QuotationBatchEntry(BaseModel):
    """One vendor quotation inside a batch ingestion request."""

    vendor_name: str = Field(min_length=1, max_length=200)
    manufacturer: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=200)
    part_number: str | None = Field(default=None, max_length=200)
    technical_revision: str = Field(default="R1", min_length=1, max_length=50)
    price: str | None = None
    currency: str | None = None
    lead_time: str | None = None
    warranty: str | None = None
    source_text: str | None = None


class QuotationBatchResponse(BaseModel):
    """Atomically ingested quotations and their extracted documents."""

    package_id: int
    offers: list[OfferRead]
    document_ids: list[int]


class DecisionCreate(BaseModel):
    selected_offer_id: int = Field(ge=1)
    rationale: str = Field(min_length=1, max_length=5000)


class DecisionRead(BaseModel):
    id: int
    package_id: int
    selected_offer_id: int
    decision_status: str
    rationale: str
    decided_by_user_id: int
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class AuditEventRead(BaseModel):
    id: int
    package_id: int
    offer_id: int | None
    actor_user_id: int
    event_type: str
    from_status: str | None
    to_status: str | None
    note: str | None
    created_at: datetime


class ProductCategoryParameterRead(BaseModel):
    key: str
    label: str
    mandatory: bool
    unit: str | None


class ProductCategoryRead(BaseModel):
    key: str
    name: str
    description: str
    parameters: list[ProductCategoryParameterRead]


class LifecycleEventCreate(BaseModel):
    asset_id: str = Field(min_length=1, max_length=200)
    event_type: str = Field(min_length=1, max_length=30)
    event_date: datetime
    description: str = Field(min_length=1, max_length=10000)
    evidence: str | None = Field(default=None, max_length=10000)
    offer_id: int | None = Field(default=None, ge=1)


class LifecycleEventRead(LifecycleEventCreate):
    id: int
    package_id: int
    created_by_user_id: int
    created_at: datetime

    model_config = {"from_attributes": True}


class AssetProductCreate(BaseModel):
    asset_id: str = Field(min_length=1, max_length=200)
    offer_id: int | None = Field(default=None, ge=1)
    manufacturer: str | None = Field(default=None, max_length=200)
    model: str | None = Field(default=None, max_length=200)
    part_number: str | None = Field(default=None, max_length=200)
    serial_number: str | None = Field(default=None, max_length=200)
    installation_date: datetime | None = None
    commissioning_date: datetime | None = None
    warranty_start: datetime | None = None
    warranty_end: datetime | None = None
    status: str = Field(default="ACTIVE", min_length=1, max_length=30)


class AssetProductRead(AssetProductCreate):
    id: int
    package_id: int

    model_config = {"from_attributes": True}


class LifecycleCostCreate(BaseModel):
    asset_id: str = Field(min_length=1, max_length=200)
    event_id: int | None = Field(default=None, ge=1)
    cost_type: str = Field(min_length=1, max_length=30)
    amount: float = Field(ge=0)
    currency: str = Field(default="USD", min_length=1, max_length=10)
    cost_date: datetime
    description: str = Field(min_length=1, max_length=10000)
    evidence: str | None = Field(default=None, max_length=10000)


class LifecycleCostRead(LifecycleCostCreate):
    id: int
    package_id: int
    created_by_user_id: int
    created_at: datetime

    model_config = {"from_attributes": True}


class SubscriptionLifecycleUpdate(BaseModel):
    plan_key: str = Field(min_length=1, max_length=30)
    status: str = Field(default="ACTIVE", min_length=1, max_length=30)
    billing_provider: str | None = Field(default=None, max_length=30)
    external_customer_id: str | None = Field(default=None, max_length=200)
    external_subscription_id: str | None = Field(default=None, max_length=200)
    current_period_start: datetime | None = None
    current_period_end: datetime | None = None


class SubscriptionPlanRead(BaseModel):
    key: str
    name: str
    monthly_price_usd: float
    limits: dict[str, int]


class OrganizationSubscriptionRead(BaseModel):
    id: int
    organization_id: int
    plan_key: str
    status: str
    billing_provider: str | None
    external_customer_id: str | None
    external_subscription_id: str | None
    current_period_start: datetime
    current_period_end: datetime
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class UsageRecordCreate(BaseModel):
    metric: str = Field(min_length=1, max_length=50)
    quantity: float = Field(gt=0)
    source_type: str | None = Field(default=None, max_length=50)
    source_id: int | None = Field(default=None, ge=1)


class UsageRecordRead(UsageRecordCreate):
    id: int
    organization_id: int
    recorded_at: datetime

    model_config = {"from_attributes": True}


class UsageSummaryResponse(BaseModel):
    organization_id: int
    plan_key: str
    period_start: datetime
    period_end: datetime
    usage: dict[str, float]
    limits: dict[str, int]


class BillingWebhookEventRead(BaseModel):
    id: int
    organization_id: int | None
    provider: str
    external_event_id: str
    event_type: str
    payload_hash: str
    status: str
    received_at: datetime
    processed_at: datetime | None
    error: str | None

    model_config = {"from_attributes": True}


class UsageReconciliationResponse(BaseModel):
    organization_id: int
    subscription_status: str
    plan_key: str
    period_start: datetime
    period_end: datetime
    usage: dict[str, float]
    limits: dict[str, int]
    exceeded_metrics: list[str]
    inactive: bool
    period_expired: bool
    unknown_metrics: list[str] = []
    negative_usage_metrics: list[str] = []


class SubscriptionRolloverResponse(BaseModel):
    organization_id: int
    rolled_over: bool
    previous_period_start: datetime
    previous_period_end: datetime
    current_period_start: datetime
    current_period_end: datetime
    status: str
    plan_key: str


class CommercialReconciliationResponse(BaseModel):
    processed: int
    rolled_over: int
    unchanged: int


class CommercialReconciliationRunRead(BaseModel):
    id: int
    processed: int
    rolled_over: int
    unchanged: int
    status: str
    started_at: datetime
    completed_at: datetime | None
    error: str | None

    model_config = {"from_attributes": True}


class CommercialReconciliationHealthResponse(BaseModel):
    status: str
    last_run_status: str | None
    last_run_completed_at: datetime | None
    last_run_processed: int | None
    last_run_rolled_over: int | None
    last_run_error: str | None