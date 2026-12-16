"""Commercial entitlement and usage metering foundations."""

from __future__ import annotations

import hmac
import os
from datetime import UTC, datetime, timedelta
from typing import TypedDict

from fastapi import APIRouter, Depends, Header, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from industrial_rfq.api.auth import get_current_user, is_member, require_role
from industrial_rfq.api.db import (
    CommercialReconciliationRun,
    OrganizationSubscription,
    UsageRecord,
    User,
    get_db,
)
from industrial_rfq.platform.reconciliation import (
    _as_utc,
    rollover_if_expired,
    run_commercial_reconciliation,
)
from industrial_rfq.api.schemas import (
    CommercialReconciliationHealthResponse,
    CommercialReconciliationResponse,
    CommercialReconciliationRunRead,
    OrganizationSubscriptionRead,
    SubscriptionLifecycleUpdate,
    SubscriptionPlanRead,
    SubscriptionRolloverResponse,
    UsageReconciliationResponse,
    UsageRecordCreate,
    UsageRecordRead,
    UsageSummaryResponse,
)


class PlanConfig(TypedDict):
    name: str
    monthly_price_usd: float
    limits: dict[str, int]


router = APIRouter(tags=["commercial"])

PLANS: dict[str, PlanConfig] = {
    "STARTER": {
        "name": "Starter",
        "monthly_price_usd": 0.0,
        "limits": {"procurement_packages": 10, "vendor_offers": 50, "documents": 100},
    },
    "PRO": {
        "name": "Professional",
        "monthly_price_usd": 199.0,
        "limits": {"procurement_packages": 100, "vendor_offers": 1000, "documents": 2000},
    },
    "ENTERPRISE": {
        "name": "Enterprise",
        "monthly_price_usd": 0.0,
        "limits": {"procurement_packages": -1, "vendor_offers": -1, "documents": -1},
    },
}



def _usage_total(db: Session, organization_id: int, metric: str, subscription: OrganizationSubscription) -> float:
    rows = db.scalars(
        select(UsageRecord).where(
            UsageRecord.organization_id == organization_id,
            UsageRecord.metric == metric,
            UsageRecord.recorded_at >= subscription.current_period_start,
            UsageRecord.recorded_at < subscription.current_period_end,
        )
    ).all()
    return sum(row.quantity for row in rows)


def enforce_limit(db: Session, organization_id: int, metric: str, quantity: float = 1.0) -> None:
    _subscription(db, organization_id)
    subscription = db.scalar(
        select(OrganizationSubscription)
        .where(OrganizationSubscription.organization_id == organization_id)
        .with_for_update()
    )
    if subscription is None:
        raise RuntimeError("organization subscription disappeared during entitlement check")
    if subscription.status != "ACTIVE":
        raise HTTPException(status_code=402, detail="subscription is not active")
    limit = PLANS[subscription.plan_key]["limits"].get(metric)
    if limit is None or limit < 0:
        return
    if _usage_total(db, organization_id, metric, subscription) + quantity > limit:
        raise HTTPException(status_code=429, detail=f"{metric} plan limit exceeded")


def _member(db: Session, user: User, organization_id: int) -> None:
    if not is_member(db, user.id, organization_id):
        raise HTTPException(status_code=404, detail="organization not found")


def _require_reconciliation_secret(provided: str | None) -> None:
    """Authenticate internal reconciliation callers with a timing-safe compare."""
    expected = os.getenv("INDUSTRIAL_RFQ_INTERNAL_RECONCILIATION_SECRET")
    if not expected:
        raise HTTPException(
            status_code=503,
            detail="commercial reconciliation secret is not configured",
        )
    if not provided or not hmac.compare_digest(provided, expected):
        raise HTTPException(status_code=401, detail="invalid commercial reconciliation secret")


def _owner(db: Session, user: User, organization_id: int) -> None:
    """Privileged commercial operations are OWNER-only (403 for members)."""
    require_role(db, user, organization_id, "OWNER")


def _subscription(
    db: Session,
    organization_id: int,
    *,
    auto_rollover: bool = True,
) -> OrganizationSubscription:
    subscription = db.scalar(
        select(OrganizationSubscription).where(
            OrganizationSubscription.organization_id == organization_id
        )
    )
    if subscription is not None:
        if (
            auto_rollover
            and subscription.status in {"ACTIVE", "TRIALING", "PAST_DUE"}
            and rollover_if_expired(subscription, datetime.now(UTC))
        ):
            db.commit()
            db.refresh(subscription)
        return subscription
    now = datetime.now(UTC)
    subscription = OrganizationSubscription(
        organization_id=organization_id,
        plan_key="STARTER",
        status="ACTIVE",
        current_period_start=now,
        current_period_end=now + timedelta(days=30),
    )
    db.add(subscription)
    db.commit()
    db.refresh(subscription)
    return subscription


@router.get("/commercial/plans", response_model=list[SubscriptionPlanRead])
def list_plans() -> list[SubscriptionPlanRead]:
    return [SubscriptionPlanRead(key=key, **value) for key, value in PLANS.items()]


@router.get(
    "/organizations/{organization_id}/subscription",
    response_model=OrganizationSubscriptionRead,
)
def get_subscription(
    organization_id: int,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(get_current_user),  # noqa: B008
) -> OrganizationSubscription:
    _member(db, user, organization_id)
    return _subscription(db, organization_id)


@router.put(
    "/organizations/{organization_id}/subscription",
    response_model=OrganizationSubscriptionRead,
)
def update_subscription(
    organization_id: int,
    payload: SubscriptionLifecycleUpdate,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(get_current_user),  # noqa: B008
) -> OrganizationSubscription:
    _owner(db, user, organization_id)
    if payload.plan_key not in PLANS:
        raise HTTPException(status_code=422, detail="unknown subscription plan")
    if payload.status not in {"ACTIVE", "PAST_DUE", "CANCELED", "TRIALING", "PAUSED"}:
        raise HTTPException(status_code=422, detail="invalid subscription status")
    subscription = _subscription(db, organization_id)
    subscription.plan_key = payload.plan_key
    subscription.status = payload.status
    if subscription.status in {"ACTIVE", "TRIALING", "PAST_DUE"}:
        rollover_if_expired(subscription, datetime.now(UTC))
    subscription.billing_provider = payload.billing_provider
    subscription.external_customer_id = payload.external_customer_id
    subscription.external_subscription_id = payload.external_subscription_id
    if payload.current_period_start is not None:
        subscription.current_period_start = payload.current_period_start
    if payload.current_period_end is not None:
        subscription.current_period_end = payload.current_period_end
    subscription.updated_at = datetime.now(UTC)
    db.commit()
    db.refresh(subscription)
    return subscription


@router.post(
    "/organizations/{organization_id}/usage",
    response_model=UsageRecordRead,
    status_code=status.HTTP_201_CREATED,
)
def record_usage(
    organization_id: int,
    payload: UsageRecordCreate,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(get_current_user),  # noqa: B008
) -> UsageRecord:
    _owner(db, user, organization_id)
    enforce_limit(db, organization_id, payload.metric, payload.quantity)
    db.add(UsageRecord(organization_id=organization_id, **payload.model_dump()))
    db.commit()
    record = db.scalar(
        select(UsageRecord)
        .where(UsageRecord.organization_id == organization_id)
        .order_by(UsageRecord.id.desc())
    )
    if record is None:
        raise RuntimeError("usage record was not persisted")
    return record


@router.get(
    "/organizations/{organization_id}/usage",
    response_model=UsageSummaryResponse,
)
def usage_summary(
    organization_id: int,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(get_current_user),  # noqa: B008
) -> UsageSummaryResponse:
    _member(db, user, organization_id)
    subscription = _subscription(db, organization_id)
    rows = list(
        db.scalars(
            select(UsageRecord).where(
                UsageRecord.organization_id == organization_id,
                UsageRecord.recorded_at >= subscription.current_period_start,
                UsageRecord.recorded_at < subscription.current_period_end,
            )
        ).all()
    )
    usage: dict[str, float] = {}
    for row in rows:
        usage[row.metric] = usage.get(row.metric, 0.0) + row.quantity
    return UsageSummaryResponse(
        organization_id=organization_id,
        plan_key=subscription.plan_key,
        period_start=subscription.current_period_start,
        period_end=subscription.current_period_end,
        usage=usage,
        limits=PLANS[subscription.plan_key]["limits"],
    )


@router.get(
    "/organizations/{organization_id}/usage/reconciliation",
    response_model=UsageReconciliationResponse,
)
def usage_reconciliation(
    organization_id: int,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(get_current_user),  # noqa: B008
) -> UsageReconciliationResponse:
    _member(db, user, organization_id)
    subscription = _subscription(db, organization_id)
    now = datetime.now(UTC)
    rows = db.scalars(
        select(UsageRecord).where(
            UsageRecord.organization_id == organization_id,
            UsageRecord.recorded_at >= subscription.current_period_start,
            UsageRecord.recorded_at < subscription.current_period_end,
        )
    ).all()
    usage: dict[str, float] = {}
    for row in rows:
        usage[row.metric] = usage.get(row.metric, 0.0) + row.quantity
    limits = PLANS[subscription.plan_key]["limits"]
    exceeded = [
        metric for metric, limit in limits.items()
        if limit >= 0 and usage.get(metric, 0.0) > limit
    ]
    unknown_metrics = sorted(set(usage) - set(limits))
    negative_usage_metrics = sorted(metric for metric, quantity in usage.items() if quantity < 0)
    return UsageReconciliationResponse(
        organization_id=organization_id,
        subscription_status=subscription.status,
        plan_key=subscription.plan_key,
        period_start=subscription.current_period_start,
        period_end=subscription.current_period_end,
        usage=usage,
        limits=limits,
        exceeded_metrics=exceeded,
        inactive=subscription.status != "ACTIVE",
        period_expired=_as_utc(subscription.current_period_end) <= _as_utc(now),
        unknown_metrics=unknown_metrics,
        negative_usage_metrics=negative_usage_metrics,
    )


@router.post(
    "/organizations/{organization_id}/subscription/rollover",
    response_model=SubscriptionRolloverResponse,
)
def rollover_subscription(
    organization_id: int,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(get_current_user),  # noqa: B008
) -> SubscriptionRolloverResponse:
    _member(db, user, organization_id)
    subscription = _subscription(db, organization_id, auto_rollover=False)
    previous_start = subscription.current_period_start
    previous_end = subscription.current_period_end
    rolled_over = False
    if subscription.status in {"ACTIVE", "TRIALING", "PAST_DUE"}:
        rolled_over = rollover_if_expired(subscription, datetime.now(UTC))
    if rolled_over:
        db.commit()
        db.refresh(subscription)
    return SubscriptionRolloverResponse(
        organization_id=organization_id,
        rolled_over=rolled_over,
        previous_period_start=previous_start,
        previous_period_end=previous_end,
        current_period_start=subscription.current_period_start,
        current_period_end=subscription.current_period_end,
        status=subscription.status,
        plan_key=subscription.plan_key,
    )


@router.post(
    "/commercial/internal/reconcile",
    response_model=CommercialReconciliationResponse,
)
def reconcile_commercial_state(
    x_commercial_reconciliation_secret: str | None = Header(default=None),
    db: Session = Depends(get_db),  # noqa: B008
) -> CommercialReconciliationResponse:
    _require_reconciliation_secret(x_commercial_reconciliation_secret)
    return run_commercial_reconciliation(db)


@router.get(
    "/commercial/internal/reconcile/runs",
    response_model=list[CommercialReconciliationRunRead],
)
def reconciliation_runs(
    x_commercial_reconciliation_secret: str | None = Header(default=None),
    db: Session = Depends(get_db),  # noqa: B008
) -> list[CommercialReconciliationRun]:
    _require_reconciliation_secret(x_commercial_reconciliation_secret)
    return list(
        db.scalars(
            select(CommercialReconciliationRun).order_by(CommercialReconciliationRun.id.desc()).limit(50)
        ).all()
    )


@router.get(
    "/commercial/internal/reconcile/health",
    response_model=CommercialReconciliationHealthResponse,
)
def reconciliation_health(
    x_commercial_reconciliation_secret: str | None = Header(default=None),
    db: Session = Depends(get_db),  # noqa: B008
) -> CommercialReconciliationHealthResponse:
    _require_reconciliation_secret(x_commercial_reconciliation_secret)
    last_run = db.scalar(
        select(CommercialReconciliationRun)
        .order_by(CommercialReconciliationRun.id.desc())
        .limit(1)
    )
    if last_run is None:
        return CommercialReconciliationHealthResponse(
            status="NO_RUNS",
            last_run_status=None,
            last_run_completed_at=None,
            last_run_processed=None,
            last_run_rolled_over=None,
            last_run_error=None,
        )
    status_value = "HEALTHY" if last_run.status == "COMPLETED" else "DEGRADED"
    return CommercialReconciliationHealthResponse(
        status=status_value,
        last_run_status=last_run.status,
        last_run_completed_at=last_run.completed_at,
        last_run_processed=last_run.processed,
        last_run_rolled_over=last_run.rolled_over,
        last_run_error=last_run.error,
    )
