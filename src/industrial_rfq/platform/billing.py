"""Provider-neutral billing webhook receipt boundary."""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import cast

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from industrial_rfq.api.auth import get_current_user, is_member
from industrial_rfq.api.db import (
    BillingWebhookEvent,
    OrganizationSubscription,
    SessionLocal,
    User,
    get_db,
)
from industrial_rfq.api.schemas import BillingWebhookEventRead

router = APIRouter(tags=["billing"])

_STATUS_MAP: dict[str, str] = {
    "subscription.active": "ACTIVE",
    "subscription.updated": "ACTIVE",
    "subscription.trialing": "TRIALING",
    "subscription.past_due": "PAST_DUE",
    "subscription.canceled": "CANCELED",
    "subscription.cancelled": "CANCELED",
    "subscription.expired": "EXPIRED",
    "subscription.paused": "PAUSED",
    "subscription.resumed": "ACTIVE",
}
_SUPPORTED_EVENT_TYPES: frozenset[str] = frozenset(_STATUS_MAP)
_PROVIDER_PATTERN = re.compile(r"^[A-Z][A-Z0-9_-]{1,31}$")


def _normalize_provider(provider: str) -> str:
    normalized = provider.strip().upper()
    if not _PROVIDER_PATTERN.fullmatch(normalized):
        raise HTTPException(status_code=400, detail="invalid billing provider")
    return normalized


def _organization_id(value: object) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        try:
            return int(value)
        except ValueError:
            return None
    return None


def _subscription_from_event(
    db: Session, payload: Mapping[str, object], provider: str
) -> OrganizationSubscription | None:
    normalized_organization_id = _organization_id(payload.get("organization_id"))
    if normalized_organization_id is None:
        return None

    subscription = db.scalar(
        select(OrganizationSubscription).where(
            OrganizationSubscription.organization_id == normalized_organization_id
        )
    )
    if subscription is None:
        return None

    external_subscription_id = payload.get("subscription_id")
    if (
        subscription.external_subscription_id
        and external_subscription_id is not None
        and str(external_subscription_id) != subscription.external_subscription_id
    ):
        raise HTTPException(status_code=409, detail="billing subscription identity mismatch")

    subscription.billing_provider = provider
    external_customer_id = payload.get("customer_id")
    if external_customer_id is not None:
        subscription.external_customer_id = str(external_customer_id)
    if external_subscription_id is not None:
        subscription.external_subscription_id = str(external_subscription_id)

    event_type = str(payload.get("type", "")).strip().lower()
    mapped_status = _STATUS_MAP.get(event_type)
    if mapped_status is not None:
        subscription.status = mapped_status

        for value, attribute in (
            (payload.get("current_period_start"), "current_period_start"),
            (payload.get("current_period_end"), "current_period_end"),
        ):
            if value is not None:
                try:
                    setattr(subscription, attribute, datetime.fromisoformat(str(value)))
                except ValueError:
                    raise HTTPException(
                        status_code=400, detail=f"invalid {attribute}"
                    ) from None
    subscription.updated_at = datetime.now(UTC)
    return subscription


def _webhook_secret() -> str:
    return os.getenv("INDUSTRIAL_RFQ_BILLING_WEBHOOK_SECRET", "")


@router.post("/billing/webhooks/{provider}", status_code=202)
async def receive_billing_webhook(
    provider: str,
    request: Request,
    x_billing_webhook_secret: str | None = Header(default=None),
) -> dict[str, object]:
    normalized_provider = _normalize_provider(provider)
    secret = _webhook_secret()
    if not secret:
        raise HTTPException(status_code=503, detail="billing webhook secret is not configured")
    if not x_billing_webhook_secret or not hmac.compare_digest(x_billing_webhook_secret, secret):
        raise HTTPException(status_code=401, detail="invalid billing webhook secret")

    body = await request.body()
    try:
        raw_payload = json.loads(body)
    except json.JSONDecodeError as exc:
        raise HTTPException(status_code=400, detail="invalid webhook JSON") from exc
    if not isinstance(raw_payload, dict):
        raise HTTPException(status_code=400, detail="webhook payload must be an object")
    payload = cast(Mapping[str, object], raw_payload)

    external_event_id = str(payload.get("id", "")).strip()
    event_type = str(payload.get("type", "")).strip()
    if not external_event_id or not event_type:
        raise HTTPException(status_code=400, detail="webhook id and type are required")

    payload_hash = hashlib.sha256(body).hexdigest()
    db = SessionLocal()
    try:
        existing = db.scalar(
            select(BillingWebhookEvent).where(
                BillingWebhookEvent.provider == normalized_provider,
                BillingWebhookEvent.external_event_id == external_event_id,
            )
        )
        if existing is not None:
            if existing.payload_hash != payload_hash:
                raise HTTPException(
                    status_code=409, detail="billing webhook payload mismatch"
                ) from None
            return {"status": existing.status, "event_id": existing.id, "duplicate": True}

        organization_id = _organization_id(payload.get("organization_id"))
        event = BillingWebhookEvent(
            organization_id=organization_id,
            provider=normalized_provider,
            external_event_id=external_event_id,
            event_type=event_type,
            payload_hash=payload_hash,
            status="RECEIVED",
            received_at=datetime.now(UTC),
        )
        db.add(event)
        try:
            db.flush()
        except IntegrityError:
            db.rollback()
            existing = db.scalar(
                select(BillingWebhookEvent).where(
                    BillingWebhookEvent.provider == normalized_provider,
                    BillingWebhookEvent.external_event_id == external_event_id,
                )
            )
            if existing is None:
                raise
            if existing.payload_hash != payload_hash:
                raise HTTPException(
                    status_code=409, detail="billing webhook payload mismatch"
                ) from None
            return {"status": existing.status, "event_id": existing.id, "duplicate": True}

        try:
            _subscription_from_event(db, payload, normalized_provider)
        except HTTPException as exc:
            event.status = "FAILED"
            event.error = str(exc.detail)
            event.processed_at = datetime.now(UTC)
            db.commit()
            raise
        event.status = "PROCESSED"
        event.processed_at = datetime.now(UTC)
        db.commit()
        db.refresh(event)
        return {"status": event.status, "event_id": event.id, "duplicate": False}
    finally:
        db.close()


@router.get(
    "/organizations/{organization_id}/billing/webhooks",
    response_model=list[BillingWebhookEventRead],
)
def list_billing_webhooks(
    organization_id: int,
    db: Session = Depends(get_db),  # noqa: B008
    user: User = Depends(get_current_user),  # noqa: B008
) -> list[BillingWebhookEvent]:
    if not is_member(db, user.id, organization_id):
        raise HTTPException(status_code=404, detail="organization not found")
    return list(
        db.scalars(
            select(BillingWebhookEvent)
            .where(BillingWebhookEvent.organization_id == organization_id)
            .order_by(BillingWebhookEvent.received_at.desc())
        ).all()
    )
