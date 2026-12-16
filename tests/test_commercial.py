from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from industrial_rfq.api import app
from industrial_rfq.api.db import (
    Base,
    OrganizationMembership,
    SessionLocal,
    UsageRecord,
    engine,
)

client = TestClient(app)


def setup_function() -> None:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    client.headers.pop("Authorization", None)
    registered = client.post(
        "/auth/register",
        json={"email": "commercial@example.com", "password": "correct-horse-battery"},
    )
    assert registered.status_code == 201
    login = client.post(
        "/auth/login",
        json={"email": "commercial@example.com", "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"


def test_subscription_defaults_to_starter_and_usage_is_aggregated() -> None:
    organization = client.post("/organizations", json={"name": "Commercial Org"}).json()

    plans = client.get("/commercial/plans")
    assert plans.status_code == 200
    assert {plan["key"] for plan in plans.json()} == {"STARTER", "PRO", "ENTERPRISE"}

    subscription = client.get(f"/organizations/{organization['id']}/subscription")
    assert subscription.status_code == 200
    assert subscription.json()["plan_key"] == "STARTER"

    first = client.post(
        f"/organizations/{organization['id']}/usage",
        json={"metric": "vendor_offers", "quantity": 3, "source_type": "offer"},
    )
    second = client.post(
        f"/organizations/{organization['id']}/usage",
        json={"metric": "vendor_offers", "quantity": 2, "source_type": "offer"},
    )
    assert first.status_code == 201
    assert second.status_code == 201

    summary = client.get(f"/organizations/{organization['id']}/usage")
    assert summary.status_code == 200
    assert summary.json()["usage"]["vendor_offers"] == 5
    assert summary.json()["limits"]["vendor_offers"] == 50


def test_subscription_can_be_paused_and_resumed() -> None:
    organization = client.post("/organizations", json={"name": "Pause Org"}).json()
    org_id = organization["id"]

    paused = client.put(
        f"/organizations/{org_id}/subscription",
        json={"plan_key": "STARTER", "status": "PAUSED"},
    )
    assert paused.status_code == 200
    assert paused.json()["status"] == "PAUSED"

    # A paused subscription cannot record billable usage (402), matching the
    # webhook-driven PAUSED state the billing boundary can already set.
    blocked = client.post(
        f"/organizations/{org_id}/usage",
        json={"metric": "vendor_offers", "quantity": 1},
    )
    assert blocked.status_code == 402

    # The paused period must not auto-roll forward on read.
    current = client.get(f"/organizations/{org_id}/subscription")
    assert current.status_code == 200
    assert current.json()["status"] == "PAUSED"

    resumed = client.put(
        f"/organizations/{org_id}/subscription",
        json={"plan_key": "STARTER", "status": "ACTIVE"},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "ACTIVE"

    allowed = client.post(
        f"/organizations/{org_id}/usage",
        json={"metric": "vendor_offers", "quantity": 1},
    )
    assert allowed.status_code == 201


def _member_account(organization_id: int, email: str) -> dict[str, str]:
    """Register a second user and grant them MEMBER role in the organization."""
    registered = client.post(
        "/auth/register",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert registered.status_code == 201
    login = client.post(
        "/auth/login",
        json={"email": email, "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 200
    with SessionLocal() as db:
        db.add(
            OrganizationMembership(
                organization_id=organization_id,
                user_id=me.json()["id"],
                role="MEMBER",
            )
        )
        db.commit()
    return headers


def test_member_cannot_write_usage_but_owner_can() -> None:
    organization = client.post("/organizations", json={"name": "Usage RBAC Org"}).json()
    owner_headers = dict(client.headers)
    member_headers = _member_account(organization["id"], "member-usage-rbac@example.com")

    denied = client.post(
        f"/organizations/{organization['id']}/usage",
        json={"metric": "vendor_offers", "quantity": 1},
        headers=member_headers,
    )
    assert denied.status_code == 403

    allowed = client.post(
        f"/organizations/{organization['id']}/usage",
        json={"metric": "vendor_offers", "quantity": 1},
        headers=owner_headers,
    )
    assert allowed.status_code == 201, allowed.text

    summary = client.get(
        f"/organizations/{organization['id']}/usage",
        headers=owner_headers,
    )
    assert summary.status_code == 200
    assert summary.json()["usage"]["vendor_offers"] == 1


def test_member_cannot_change_subscription_but_owner_can() -> None:
    organization = client.post("/organizations", json={"name": "RBAC Org"}).json()
    owner_headers = dict(client.headers)
    member_headers = _member_account(organization["id"], "member-rbac@example.com")

    # Ordinary members may read commercial state...
    read = client.get(
        f"/organizations/{organization['id']}/subscription", headers=member_headers
    )
    assert read.status_code == 200
    assert read.json()["plan_key"] == "STARTER"

    # ...but cannot change plan or subscription status.
    denied = client.put(
        f"/organizations/{organization['id']}/subscription",
        json={"plan_key": "ENTERPRISE", "status": "CANCELED"},
        headers=member_headers,
    )
    assert denied.status_code == 403

    # The organization's commercial state is unchanged.
    unchanged = client.get(
        f"/organizations/{organization['id']}/subscription", headers=member_headers
    )
    assert unchanged.json()["plan_key"] == "STARTER"
    assert unchanged.json()["status"] == "ACTIVE"

    # The owner retains the privileged operation.
    allowed = client.put(
        f"/organizations/{organization['id']}/subscription",
        json={"plan_key": "PRO", "status": "ACTIVE"},
        headers=owner_headers,
    )
    assert allowed.status_code == 200
    assert allowed.json()["plan_key"] == "PRO"


def test_subscription_role_denial_differs_from_non_member_404() -> None:
    organization = client.post("/organizations", json={"name": "RBAC Gap Org"}).json()
    member_headers = _member_account(organization["id"], "member-gap@example.com")

    registered = client.post(
        "/auth/register",
        json={"email": "outsider-rbac@example.com", "password": "correct-horse-battery"},
    )
    assert registered.status_code == 201
    login = client.post(
        "/auth/login",
        json={"email": "outsider-rbac@example.com", "password": "correct-horse-battery"},
    )
    outsider_headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    payload = {"plan_key": "PRO", "status": "ACTIVE"}
    as_member = client.put(
        f"/organizations/{organization['id']}/subscription",
        json=payload,
        headers=member_headers,
    )
    as_outsider = client.put(
        f"/organizations/{organization['id']}/subscription",
        json=payload,
        headers=outsider_headers,
    )
    # A member lacks the role (403); a non-member does not learn the org exists (404).
    assert as_member.status_code == 403
    assert as_outsider.status_code == 404


def test_usage_is_tenant_isolated() -> None:
    organization = client.post("/organizations", json={"name": "Commercial Tenant"}).json()
    registered = client.post(
        "/auth/register",
        json={"email": "other@example.com", "password": "correct-horse-battery"},
    )
    assert registered.status_code == 201
    login = client.post(
        "/auth/login",
        json={"email": "other@example.com", "password": "correct-horse-battery"},
    )
    assert login.status_code == 200
    client.headers["Authorization"] = f"Bearer {login.json()['access_token']}"
    response = client.get(f"/organizations/{organization['id']}/usage")
    assert response.status_code == 404
    assert response.json()["detail"] == "organization not found"


def test_usage_limit_is_enforced() -> None:
    organization = client.post("/organizations", json={"name": "Limit Org"}).json()
    response = client.post(
        f"/organizations/{organization['id']}/usage",
        json={"metric": "vendor_offers", "quantity": 51},
    )
    assert response.status_code == 429
    assert response.json()["detail"] == "vendor_offers plan limit exceeded"


def test_subscription_lifecycle_can_bind_provider_reference() -> None:
    organization = client.post("/organizations", json={"name": "Billing Org"}).json()
    response = client.put(
        f"/organizations/{organization['id']}/subscription",
        json={
            "plan_key": "PRO",
            "status": "ACTIVE",
            "billing_provider": "STRIPE",
            "external_customer_id": "cus_test_123",
            "external_subscription_id": "sub_test_123",
        },
    )
    assert response.status_code == 200, response.text
    data = response.json()
    assert data["plan_key"] == "PRO"
    assert data["billing_provider"] == "STRIPE"
    assert data["external_customer_id"] == "cus_test_123"
    assert data["external_subscription_id"] == "sub_test_123"


def test_invalid_subscription_plan_is_rejected() -> None:
    organization = client.post("/organizations", json={"name": "Invalid Plan Org"}).json()
    response = client.put(
        f"/organizations/{organization['id']}/subscription",
        json={"plan_key": "UNKNOWN", "status": "ACTIVE"},
    )
    assert response.status_code == 422


def test_billing_webhook_requires_secret(monkeypatch) -> None:
    monkeypatch.delenv("INDUSTRIAL_RFQ_BILLING_WEBHOOK_SECRET", raising=False)
    response = client.post(
        "/billing/webhooks/stripe",
        json={"id": "evt_missing_secret", "type": "customer.subscription.updated"},
    )
    assert response.status_code == 503


def test_billing_webhook_is_idempotent(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_BILLING_WEBHOOK_SECRET", "test-secret")
    payload = {
        "id": "evt_123",
        "type": "customer.subscription.updated",
        "organization_id": 1,
    }
    headers = {"X-Billing-Webhook-Secret": "test-secret"}
    first = client.post("/billing/webhooks/stripe", json=payload, headers=headers)
    second = client.post("/billing/webhooks/stripe", json=payload, headers=headers)
    assert first.status_code == 202
    assert second.status_code == 202
    assert first.json()["duplicate"] is False
    assert second.json()["duplicate"] is True
    assert first.json()["event_id"] == second.json()["event_id"]


def test_billing_webhook_rejects_invalid_secret(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_BILLING_WEBHOOK_SECRET", "test-secret")
    response = client.post(
        "/billing/webhooks/stripe",
        json={"id": "evt_bad_secret", "type": "customer.subscription.updated"},
        headers={"X-Billing-Webhook-Secret": "wrong"},
    )
    assert response.status_code == 401


def test_billing_webhook_receipts_are_tenant_visible(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_BILLING_WEBHOOK_SECRET", "test-secret")
    organization = client.post("/organizations", json={"name": "Webhook Tenant"}).json()
    payload = {
        "id": "evt_visible",
        "type": "invoice.paid",
        "organization_id": organization["id"],
    }
    response = client.post(
        "/billing/webhooks/stripe",
        json=payload,
        headers={"X-Billing-Webhook-Secret": "test-secret"},
    )
    assert response.status_code == 202
    listed = client.get(f"/organizations/{organization['id']}/billing/webhooks")
    assert listed.status_code == 200
    assert listed.json()[0]["external_event_id"] == "evt_visible"
    assert "payload" not in listed.json()[0]


def test_billing_webhook_updates_subscription_state(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_BILLING_WEBHOOK_SECRET", "test-secret")
    organization = client.post("/organizations", json={"name": "Billing State Org"}).json()
    subscription = client.get(f"/organizations/{organization['id']}/subscription")
    assert subscription.status_code == 200

    payload = {
        "id": "evt_subscription_past_due",
        "type": "subscription.past_due",
        "organization_id": organization["id"],
        "customer_id": "cus_456",
        "subscription_id": "sub_456",
        "current_period_start": "2026-10-01T00:00:00+00:00",
        "current_period_end": "2026-11-01T00:00:00+00:00",
    }
    response = client.post(
        "/billing/webhooks/stripe",
        json=payload,
        headers={"X-Billing-Webhook-Secret": "test-secret"},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "PROCESSED"

    updated = client.get(f"/organizations/{organization['id']}/subscription")
    assert updated.status_code == 200
    data = updated.json()
    assert data["status"] == "PAST_DUE"
    assert data["external_customer_id"] == "cus_456"
    assert data["external_subscription_id"] == "sub_456"


def test_unknown_billing_event_is_receipted_without_changing_status(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_BILLING_WEBHOOK_SECRET", "test-secret")
    organization = client.post("/organizations", json={"name": "Unknown Billing Event Org"}).json()
    response = client.post(
        "/billing/webhooks/stripe",
        json={
            "id": "evt_unknown",
            "type": "invoice.payment_succeeded",
            "organization_id": organization["id"],
        },
        headers={"X-Billing-Webhook-Secret": "test-secret"},
    )
    assert response.status_code == 202
    assert response.json()["status"] == "PROCESSED"
    subscription = client.get(f"/organizations/{organization['id']}/subscription").json()
    assert subscription["status"] == "ACTIVE"


def test_usage_reconciliation_reports_consistent_entitlements() -> None:
    organization = client.post("/organizations", json={"name": "Reconciliation Org"}).json()
    usage = client.post(
        f"/organizations/{organization['id']}/usage",
        json={"metric": "vendor_offers", "quantity": 5},
    )
    assert usage.status_code == 201
    response = client.get(f"/organizations/{organization['id']}/usage/reconciliation")
    assert response.status_code == 200
    data = response.json()
    assert data["subscription_status"] == "ACTIVE"
    assert data["plan_key"] == "STARTER"
    assert data["usage"]["vendor_offers"] == 5
    assert data["exceeded_metrics"] == []
    assert data["inactive"] is False
    assert data["period_expired"] is False


def test_usage_reconciliation_detects_existing_overage_without_mutating_state() -> None:
    organization = client.post("/organizations", json={"name": "Overage Reconciliation Org"}).json()
    response = client.put(
        f"/organizations/{organization['id']}/subscription",
        json={"plan_key": "PRO", "status": "ACTIVE"},
    )
    assert response.status_code == 200

    from industrial_rfq.api.db import SessionLocal, UsageRecord
    db = SessionLocal()
    try:
        db.add(
            UsageRecord(
                organization_id=organization["id"],
                metric="vendor_offers",
                quantity=1001,
            )
        )
        db.commit()
    finally:
        db.close()

    report = client.get(f"/organizations/{organization['id']}/usage/reconciliation")
    assert report.status_code == 200
    data = report.json()
    assert data["exceeded_metrics"] == ["vendor_offers"]
    subscription = client.get(f"/organizations/{organization['id']}/subscription").json()
    assert subscription["status"] == "ACTIVE"
    assert subscription["plan_key"] == "PRO"


def test_subscription_rollover_advances_expired_period(monkeypatch) -> None:
    from datetime import UTC, datetime

    from industrial_rfq.api.db import OrganizationSubscription, SessionLocal

    organization = client.post("/organizations", json={"name": "Rollover Org"}).json()
    db = SessionLocal()
    try:
        subscription = db.query(OrganizationSubscription).filter_by(
            organization_id=organization["id"]
        ).one()
        subscription.current_period_start = datetime(2026, 1, 1, tzinfo=UTC)
        subscription.current_period_end = datetime(2026, 1, 31, tzinfo=UTC)
        db.commit()
    finally:
        db.close()

    response = client.post(f"/organizations/{organization['id']}/subscription/rollover")
    assert response.status_code == 200
    data = response.json()
    assert data["rolled_over"] is True
    assert data["current_period_start"] > data["previous_period_start"]
    assert data["current_period_end"] > data["previous_period_end"]


def test_subscription_rollover_is_idempotent_when_period_current() -> None:
    organization = client.post("/organizations", json={"name": "Current Rollover Org"}).json()
    response = client.post(f"/organizations/{organization['id']}/subscription/rollover")
    assert response.status_code == 200
    data = response.json()
    assert data["rolled_over"] is False
    assert data["current_period_start"] == data["previous_period_start"]
    assert data["current_period_end"] == data["previous_period_end"]


def test_get_subscription_automatically_rolls_active_expired_period() -> None:
    from datetime import UTC, datetime

    from industrial_rfq.api.db import OrganizationSubscription, SessionLocal

    organization = client.post("/organizations", json={"name": "Automatic Rollover Org"}).json()
    db = SessionLocal()
    try:
        subscription = db.query(OrganizationSubscription).filter_by(
            organization_id=organization["id"]
        ).one()
        subscription.current_period_start = datetime(2026, 1, 1, tzinfo=UTC)
        subscription.current_period_end = datetime(2026, 1, 31, tzinfo=UTC)
        db.commit()
    finally:
        db.close()

    response = client.get(f"/organizations/{organization['id']}/subscription")
    assert response.status_code == 200
    data = response.json()
    assert data["current_period_end"] > "2026-10-05T00:00:00+00:00"
    assert data["status"] == "ACTIVE"


def test_canceled_subscription_does_not_roll_forward() -> None:
    from datetime import UTC, datetime

    from industrial_rfq.api.db import OrganizationSubscription, SessionLocal

    organization = client.post("/organizations", json={"name": "Canceled Period Org"}).json()
    client.put(
        f"/organizations/{organization['id']}/subscription",
        json={"plan_key": "STARTER", "status": "CANCELED"},
    )
    db = SessionLocal()
    try:
        subscription = db.query(OrganizationSubscription).filter_by(
            organization_id=organization["id"]
        ).one()
        subscription.current_period_start = datetime(2026, 1, 1, tzinfo=UTC)
        subscription.current_period_end = datetime(2026, 1, 31, tzinfo=UTC)
        db.commit()
    finally:
        db.close()

    response = client.get(f"/organizations/{organization['id']}/subscription")
    assert response.status_code == 200
    assert response.json()["current_period_end"].startswith("2026-01-31")


def test_internal_reconciliation_requires_secret(monkeypatch) -> None:
    monkeypatch.delenv("INDUSTRIAL_RFQ_INTERNAL_RECONCILIATION_SECRET", raising=False)
    response = client.post("/commercial/internal/reconcile")
    assert response.status_code == 503


def test_internal_reconciliation_rolls_active_expired_subscriptions(monkeypatch) -> None:
    from datetime import UTC, datetime

    from industrial_rfq.api.db import OrganizationSubscription, SessionLocal

    monkeypatch.setenv("INDUSTRIAL_RFQ_INTERNAL_RECONCILIATION_SECRET", "reconcile-secret")
    organization = client.post("/organizations", json={"name": "Internal Reconcile Org"}).json()
    db = SessionLocal()
    try:
        subscription = db.query(OrganizationSubscription).filter_by(
            organization_id=organization["id"]
        ).one()
        subscription.current_period_start = datetime(2026, 1, 1, tzinfo=UTC)
        subscription.current_period_end = datetime(2026, 1, 31, tzinfo=UTC)
        db.commit()
    finally:
        db.close()

    response = client.post(
        "/commercial/internal/reconcile",
        headers={"X-Commercial-Reconciliation-Secret": "reconcile-secret"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["processed"] == 1
    assert data["rolled_over"] == 1
    assert data["unchanged"] == 0


def test_usage_reconciliation_reports_unknown_and_negative_usage_anomalies() -> None:
    from industrial_rfq.api.db import SessionLocal, UsageRecord

    organization = client.post("/organizations", json={"name": "Anomaly Org"}).json()
    db = SessionLocal()
    try:
        db.add_all(
            [
                UsageRecord(
                    organization_id=organization["id"],
                    metric="unknown_metric",
                    quantity=3,
                ),
                UsageRecord(
                    organization_id=organization["id"],
                    metric="vendor_offers",
                    quantity=-2,
                ),
            ]
        )
        db.commit()
    finally:
        db.close()

    response = client.get(f"/organizations/{organization['id']}/usage/reconciliation")
    assert response.status_code == 200
    data = response.json()
    assert data["unknown_metrics"] == ["unknown_metric"]
    assert data["negative_usage_metrics"] == ["vendor_offers"]


def test_internal_reconciliation_creates_audit_run(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_INTERNAL_RECONCILIATION_SECRET", "reconcile-secret")
    client.post("/organizations", json={"name": "Audit Run Org"})
    response = client.post(
        "/commercial/internal/reconcile",
        headers={"X-Commercial-Reconciliation-Secret": "reconcile-secret"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["processed"] == 1
    runs = client.get(
        "/commercial/internal/reconcile/runs",
        headers={"X-Commercial-Reconciliation-Secret": "reconcile-secret"},
    )
    assert runs.status_code == 200
    run = runs.json()[0]
    assert run["status"] == "COMPLETED"
    assert run["processed"] == 1
    assert run["rolled_over"] == 0
    assert run["unchanged"] == 1
    assert run["completed_at"] is not None
    assert run["error"] is None


def test_reconciliation_health_reports_no_runs(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_INTERNAL_RECONCILIATION_SECRET", "reconcile-secret")
    response = client.get(
        "/commercial/internal/reconcile/health",
        headers={"X-Commercial-Reconciliation-Secret": "reconcile-secret"},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "NO_RUNS"


def test_reconciliation_health_reports_latest_completed_run(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_INTERNAL_RECONCILIATION_SECRET", "reconcile-secret")
    run = client.post(
        "/commercial/internal/reconcile",
        headers={"X-Commercial-Reconciliation-Secret": "reconcile-secret"},
    )
    assert run.status_code == 200

    response = client.get(
        "/commercial/internal/reconcile/health",
        headers={"X-Commercial-Reconciliation-Secret": "reconcile-secret"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "HEALTHY"
    assert data["last_run_status"] == "COMPLETED"
    assert data["last_run_completed_at"] is not None


def test_scheduler_safe_reconciliation_runner_records_completion() -> None:
    from industrial_rfq.api.db import CommercialReconciliationRun, SessionLocal
    from industrial_rfq.platform.reconciliation import run_commercial_reconciliation

    client.post("/organizations", json={"name": "Scheduler Runner Org"})
    db = SessionLocal()
    try:
        result = run_commercial_reconciliation(db)
        assert result.processed == 1
        run = db.query(CommercialReconciliationRun).order_by(CommercialReconciliationRun.id.desc()).first()
        assert run is not None
        assert run.status == "COMPLETED"
        assert run.completed_at is not None
    finally:
        db.close()


def test_package_creation_consumes_and_enforces_package_entitlement() -> None:
    organization = client.post("/organizations", json={"name": "Package Entitlement Org"}).json()
    project = client.post(
        "/projects",
        json={"organization_id": organization["id"], "name": "Project"},
    ).json()
    with SessionLocal() as db:
        db.add(
            UsageRecord(
                organization_id=organization["id"],
                metric="procurement_packages",
                quantity=9.0,
            )
        )
        db.commit()

    first = client.post(
        "/packages",
        json={
            "project_id": project["id"],
            "name": "Package 10",
            "category": "MOTOR",
            "requirements": [],
        },
    )
    assert first.status_code == 201, first.text

    blocked = client.post(
        "/packages",
        json={
            "project_id": project["id"],
            "name": "Package 11",
            "category": "MOTOR",
            "requirements": [],
        },
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "procurement_packages plan limit exceeded"

    summary = client.get(f"/organizations/{organization['id']}/usage")
    assert summary.status_code == 200
    assert summary.json()["usage"]["procurement_packages"] == 10


def test_vendor_offer_creation_consumes_and_enforces_offer_entitlement() -> None:
    organization = client.post("/organizations", json={"name": "Offer Entitlement Org"}).json()
    project = client.post(
        "/projects",
        json={"organization_id": organization["id"], "name": "Project"},
    ).json()
    package = client.post(
        "/packages",
        json={
            "project_id": project["id"],
            "name": "Motor Package",
            "category": "MOTOR",
            "requirements": [],
        },
    ).json()
    with SessionLocal() as db:
        db.add(
            UsageRecord(
                organization_id=organization["id"],
                metric="vendor_offers",
                quantity=49.0,
            )
        )
        db.commit()

    first = client.post(
        f"/packages/{package['id']}/offers",
        json={"vendor_name": "Vendor A", "technical_revision": "R1"},
    )
    assert first.status_code == 201, first.text

    blocked = client.post(
        f"/packages/{package['id']}/offers",
        json={"vendor_name": "Vendor B", "technical_revision": "R1"},
    )
    assert blocked.status_code == 429
    assert blocked.json()["detail"] == "vendor_offers plan limit exceeded"

    summary = client.get(f"/organizations/{organization['id']}/usage")
    assert summary.status_code == 200
    assert summary.json()["usage"]["vendor_offers"] == 50


def test_quotation_batch_is_blocked_by_document_entitlement_before_persistence() -> None:
    organization = client.post("/organizations", json={"name": "Document Entitlement Org"}).json()
    project = client.post(
        "/projects",
        json={"organization_id": organization["id"], "name": "Project"},
    ).json()
    package = client.post(
        "/packages",
        json={
            "project_id": project["id"],
            "name": "Motor Package",
            "category": "MOTOR",
            "requirements": [],
        },
    ).json()
    with SessionLocal() as db:
        db.add(
            UsageRecord(
                organization_id=organization["id"],
                metric="documents",
                quantity=100.0,
            )
        )
        db.commit()

    response = client.post(
        f"/packages/{package['id']}/quotations/batch",
        data={"entries": '[{"vendor_name":"Vendor A","technical_revision":"R1"}]'},
        files={"files": ("quote.txt", b"Rated voltage: 415 V", "text/plain")},
    )
    assert response.status_code == 429
    assert response.json()["detail"] == "documents plan limit exceeded"

    summary = client.get(f"/organizations/{organization['id']}/usage")
    assert summary.status_code == 200
    assert summary.json()["usage"].get("documents", 0) == 100


def _reconciliation_failure_sentinel() -> str:
    return (
        "SYNTHETIC_PRIVATE_EXCEPTION_TEXT: connection failed: "
        "postgresql://synthetic_user:SYNTHETIC_FAKE_PASSWORD@db.example.invalid/tenant"
    )


class FailingReconciliationSession:
    def __init__(
        self,
        *,
        fail_initial_flush: bool = False,
        fail_failure_commit: bool = False,
        fail_rollback: bool = False,
    ) -> None:
        self.added: list[object] = []
        self.committed: list[object] = []
        self.fail_initial_flush = fail_initial_flush
        self.fail_failure_commit = fail_failure_commit
        self.fail_rollback = fail_rollback
        self.flush_calls = 0
        self.rollback_calls = 0
        self.commit_calls = 0

    def add(self, value: object) -> None:
        self.added.append(value)

    def flush(self) -> None:
        self.flush_calls += 1
        if self.fail_initial_flush and self.flush_calls == 1:
            raise RuntimeError(_reconciliation_failure_sentinel())

    def scalars(self, _statement: object) -> object:
        raise RuntimeError(_reconciliation_failure_sentinel())

    def rollback(self) -> None:
        self.rollback_calls += 1
        if self.fail_rollback:
            raise RuntimeError(f"rollback failed: {_reconciliation_failure_sentinel()}")

    def commit(self) -> None:
        self.commit_calls += 1
        if self.fail_failure_commit:
            raise OSError(f"commit failed: {_reconciliation_failure_sentinel()}")
        self.committed.extend(self.added)


def _assert_reconciliation_error_is_sanitized(
    exc_info: pytest.ExceptionInfo[Exception], log_text: str
) -> None:
    assert exc_info.value.status_code == 500  # type: ignore[attr-defined]
    assert exc_info.value.detail == "commercial reconciliation failed"  # type: ignore[attr-defined]
    combined_output = f"{exc_info.value!s} {log_text}"
    for secret in (
        "SYNTHETIC_PRIVATE_EXCEPTION_TEXT",
        "SYNTHETIC_FAKE_PASSWORD",
        "synthetic_user",
        "db.example.invalid",
        "postgresql://",
    ):
        assert secret not in combined_output


def test_reconciliation_initial_flush_failure_is_sanitized(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from fastapi import HTTPException

    from industrial_rfq.api.db import CommercialReconciliationRun
    from industrial_rfq.platform.reconciliation import run_commercial_reconciliation

    caplog.set_level(logging.ERROR, logger="industrial_rfq.platform.reconciliation")
    db = FailingReconciliationSession(fail_initial_flush=True)

    with pytest.raises(HTTPException) as exc_info:
        run_commercial_reconciliation(db)  # type: ignore[arg-type]

    _assert_reconciliation_error_is_sanitized(exc_info, caplog.text)
    assert db.flush_calls == 1
    assert db.rollback_calls == 1
    assert db.commit_calls == 1
    failed_runs = [
        item
        for item in db.committed
        if isinstance(item, CommercialReconciliationRun) and item.status == "FAILED"
    ]
    assert len(failed_runs) == 1
    assert failed_runs[0].error == "reconciliation failed (RuntimeError)"


def test_reconciliation_operation_failure_persists_only_safe_error_type(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from fastapi import HTTPException

    from industrial_rfq.api.db import CommercialReconciliationRun
    from industrial_rfq.platform.reconciliation import run_commercial_reconciliation

    caplog.set_level(logging.ERROR, logger="industrial_rfq.platform.reconciliation")
    db = FailingReconciliationSession()

    with pytest.raises(HTTPException) as exc_info:
        run_commercial_reconciliation(db)  # type: ignore[arg-type]

    _assert_reconciliation_error_is_sanitized(exc_info, caplog.text)
    assert db.flush_calls == 1
    assert db.rollback_calls == 1
    assert db.commit_calls == 1
    failed_runs = [
        item
        for item in db.committed
        if isinstance(item, CommercialReconciliationRun) and item.status == "FAILED"
    ]
    assert len(failed_runs) == 1
    assert failed_runs[0].error == "reconciliation failed (RuntimeError)"


def test_reconciliation_failure_record_commit_failure_is_sanitized(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from fastapi import HTTPException

    from industrial_rfq.api.db import CommercialReconciliationRun
    from industrial_rfq.platform.reconciliation import run_commercial_reconciliation

    caplog.set_level(logging.ERROR, logger="industrial_rfq.platform.reconciliation")
    db = FailingReconciliationSession(fail_failure_commit=True)

    with pytest.raises(HTTPException) as exc_info:
        run_commercial_reconciliation(db)  # type: ignore[arg-type]

    _assert_reconciliation_error_is_sanitized(exc_info, caplog.text)
    assert db.flush_calls == 1
    assert db.rollback_calls == 2
    assert db.commit_calls == 1
    assert "failure-record persistence failed (OSError)" in caplog.text
    assert "failure record was not persisted" in caplog.text
    assert not any(
        isinstance(item, CommercialReconciliationRun) and item.status == "FAILED"
        for item in db.committed
    )


def test_reconciliation_rollback_failure_is_sanitized(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from fastapi import HTTPException

    from industrial_rfq.api.db import CommercialReconciliationRun
    from industrial_rfq.platform.reconciliation import run_commercial_reconciliation

    caplog.set_level(logging.ERROR, logger="industrial_rfq.platform.reconciliation")
    db = FailingReconciliationSession(fail_rollback=True)

    with pytest.raises(HTTPException) as exc_info:
        run_commercial_reconciliation(db)  # type: ignore[arg-type]

    _assert_reconciliation_error_is_sanitized(exc_info, caplog.text)
    assert db.rollback_calls == 1
    assert db.commit_calls == 1
    assert "rollback failed (RuntimeError)" in caplog.text
    failed_runs = [
        item
        for item in db.committed
        if isinstance(item, CommercialReconciliationRun) and item.status == "FAILED"
    ]
    assert len(failed_runs) == 1



def test_reconciliation_cleanup_rollback_failure_is_sanitized(
    caplog: pytest.LogCaptureFixture,
) -> None:
    import logging

    from fastapi import HTTPException

    from industrial_rfq.platform.reconciliation import run_commercial_reconciliation

    caplog.set_level(logging.ERROR, logger="industrial_rfq.platform.reconciliation")
    db = FailingReconciliationSession(
        fail_failure_commit=True,
        fail_rollback=True,
    )

    with pytest.raises(HTTPException) as exc_info:
        run_commercial_reconciliation(db)  # type: ignore[arg-type]

    _assert_reconciliation_error_is_sanitized(exc_info, caplog.text)
    assert db.rollback_calls == 2
    assert db.commit_calls == 1
    assert "failure-record persistence failed (OSError)" in caplog.text
    assert "cleanup rollback failed (RuntimeError)" in caplog.text
    assert "failure record was not persisted" in caplog.text
