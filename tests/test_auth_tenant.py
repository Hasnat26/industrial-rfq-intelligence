"""Authentication and server-side tenant-isolation tests.

Covers registration/login, unauthenticated rejection, and the full
cross-tenant matrix: reads, mutations, documents, and workflow actions
between Organization A and Organization B.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from industrial_rfq.api import ratelimit
from industrial_rfq.api.app import app
from industrial_rfq.api.db import AuthSession, Base, SessionLocal, User, engine

client = TestClient(app)

PASSWORD = "correct-horse-battery"


def setup_function() -> None:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    client.headers.pop("Authorization", None)


def _account(email: str) -> dict[str, str]:
    """Register, log in, and return Authorization headers for the user."""
    registered = client.post(
        "/auth/register", json={"email": email, "password": PASSWORD}
    )
    assert registered.status_code == 201, registered.text
    return _login(email)


def _login(email: str, password: str = PASSWORD) -> dict[str, str]:
    logged_in = client.post(
        "/auth/login", json={"email": email, "password": password}
    )
    assert logged_in.status_code == 200, logged_in.text
    return {"Authorization": f"Bearer {logged_in.json()['access_token']}"}


def _seed_tenant(email: str, org_name: str) -> dict:
    """Create a user with an org, project, package, offer, document, and issues."""
    headers = _account(email)
    organization = client.post(
        "/organizations", json={"name": org_name}, headers=headers
    )
    assert organization.status_code == 201, organization.text
    project = client.post(
        "/projects",
        json={"organization_id": organization.json()["id"], "name": f"{org_name} Project"},
        headers=headers,
    )
    assert project.status_code == 201, project.text
    package = client.post(
        "/packages",
        json={
            "project_id": project.json()["id"],
            "name": "Motor Package",
            "category": "MOTOR",
            "mode": "PROJECT_EPC",
            "requirements": [
                {"tag": "R-01", "parameter": "Rated voltage", "required_value": "415 V"}
            ],
        },
        headers=headers,
    )
    assert package.status_code == 201, package.text
    offer = client.post(
        f"/packages/{package.json()['id']}/offers",
        json={"vendor_name": "Vendor A", "price": "1000", "currency": "USD"},
        headers=headers,
    )
    assert offer.status_code == 201, offer.text
    document = client.post(
        f"/offers/{offer.json()['id']}/documents",
        files={"file": ("offer.txt", b"Rated voltage: 415 V", "text/plain")},
        headers=headers,
    )
    assert document.status_code == 201, document.text
    deviation = client.post(
        f"/offers/{offer.json()['id']}/deviations",
        json={
            "parameter": "Rated voltage",
            "severity": "MINOR",
            "description": "Vendor proposes 400 V design.",
        },
        headers=headers,
    )
    assert deviation.status_code == 201, deviation.text
    clarification = client.post(
        f"/offers/{offer.json()['id']}/clarifications",
        json={"question": "Confirm voltage basis.", "status": "ANSWERED", "response": "415 V"},
        headers=headers,
    )
    assert clarification.status_code == 201, clarification.text
    return {
        "headers": headers,
        "organization": organization.json(),
        "project": project.json(),
        "package": package.json(),
        "offer": offer.json(),
        "document": document.json(),
        "deviation": deviation.json(),
        "clarification": clarification.json(),
    }


def test_register_and_login_success() -> None:
    headers = _account("alice@example.com")
    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["email"] == "alice@example.com"
    assert me.json()["organizations"] == []

    organization = client.post(
        "/organizations", json={"name": "Org A"}, headers=headers
    )
    assert organization.status_code == 201
    me = client.get("/auth/me", headers=headers).json()
    assert me["organizations"][0]["organization_id"] == organization.json()["id"]
    assert me["organizations"][0]["role"] == "OWNER"

    duplicate = client.post(
        "/auth/register", json={"email": "alice@example.com", "password": PASSWORD}
    )
    assert duplicate.status_code == 409


def test_login_wrong_password_rejected() -> None:
    _account("bob@example.com")
    wrong = client.post(
        "/auth/login",
        json={"email": "bob@example.com", "password": "not-the-password"},
    )
    assert wrong.status_code == 401
    assert "WWW-Authenticate" in wrong.headers


def test_login_unknown_user_rejected() -> None:
    unknown = client.post(
        "/auth/login",
        json={"email": "ghost@example.com", "password": "whatever-pass"},
    )
    assert unknown.status_code == 401


def test_password_and_token_never_stored_in_plaintext() -> None:
    _account("carol@example.com")
    headers = _login("carol@example.com")
    token = headers["Authorization"].removeprefix("Bearer ")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "carol@example.com"))
        assert user is not None
        assert PASSWORD not in user.password_hash
        assert user.password_hash.startswith("pbkdf2_sha256$")
        session = db.scalar(select(AuthSession).where(AuthSession.user_id == user.id))
        assert session is not None
        assert session.token_hash != token
        assert token not in session.token_hash


def test_unauthenticated_requests_rejected() -> None:
    seeded = _seed_tenant("dave@example.com", "Org D")
    package_id = seeded["package"]["id"]
    offer_id = seeded["offer"]["id"]
    protected = [
        ("GET", f"/packages/{package_id}/rfq"),
        ("GET", f"/packages/{package_id}/offers"),
        ("GET", f"/packages/{package_id}/comparison"),
        ("GET", f"/packages/{package_id}/evidence"),
        ("GET", f"/documents/{seeded['document']['id']}"),
        ("GET", "/auth/me"),
        ("POST", "/organizations"),
        ("POST", "/projects"),
        ("POST", "/packages"),
        ("POST", f"/packages/{package_id}/offers"),
        ("POST", f"/offers/{offer_id}/claims"),
        ("POST", f"/offers/{offer_id}/technical-status"),
        ("POST", f"/offers/{offer_id}/revisions"),
        ("POST", f"/offers/{offer_id}/deviations"),
        ("POST", f"/offers/{offer_id}/clarifications"),
        ("POST", f"/offers/{offer_id}/documents"),
        ("POST", f"/packages/{package_id}/technical-lock"),
        ("POST", f"/packages/{package_id}/commercial-open"),
        ("POST", f"/deviations/{seeded['deviation']['id']}/resolve"),
        ("POST", f"/clarifications/{seeded['clarification']['id']}/close"),
    ]
    for method, path in protected:
        response = client.request(method, path, json={})
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
        assert "WWW-Authenticate" in response.headers, path

    assert client.get("/health").status_code == 200
    assert client.get(f"/packages/{package_id}/rfq").headers.get(
        "WWW-Authenticate"
    ) is not None

def test_product_category_detail_requires_auth_and_handles_lookup_boundaries() -> None:
    """The shared category catalogue is authenticated, not tenant-owned data."""
    anonymous = client.get("/product-categories/MOTOR")
    assert anonymous.status_code == 401
    assert "WWW-Authenticate" in anonymous.headers

    headers = _account("category-owner@example.com")
    category = client.get("/product-categories/motor", headers=headers)
    assert category.status_code == 200
    assert category.json()["key"] == "MOTOR"
    assert "rated_voltage" in {item["key"] for item in category.json()["parameters"]}

    missing = client.get("/product-categories/UNKNOWN", headers=headers)
    assert missing.status_code == 404
    assert missing.json()["detail"] == "product category not found"

def test_invalid_bearer_token_rejected() -> None:
    forged = {"Authorization": "Bearer not-a-real-token"}
    assert client.get("/auth/me", headers=forged).status_code == 401
    malformed = {"Authorization": "Bearer "}
    assert client.get("/auth/me", headers=malformed).status_code == 401


def test_same_tenant_access_succeeds() -> None:
    seeded = _seed_tenant("erin@example.com", "Org E")
    headers = seeded["headers"]
    package_id = seeded["package"]["id"]
    offer_id = seeded["offer"]["id"]

    assert client.get(f"/packages/{package_id}/rfq", headers=headers).status_code == 200
    offers = client.get(f"/packages/{package_id}/offers", headers=headers)
    assert offers.status_code == 200
    assert len(offers.json()) == 1
    assert (
        client.get(f"/packages/{package_id}/comparison", headers=headers).status_code
        == 200
    )
    assert (
        client.get(f"/packages/{package_id}/evidence", headers=headers).status_code == 200
    )
    assert (
        client.get(f"/documents/{seeded['document']['id']}", headers=headers).status_code
        == 200
    )

    status_update = client.post(
        f"/offers/{offer_id}/technical-status",
        json={"status": "ACCEPTED"},
        headers=headers,
    )
    assert status_update.status_code == 200
    resolved = client.post(
        f"/deviations/{seeded['deviation']['id']}/resolve",
        json={"note": "Engineering accepted the deviation."},
        headers=headers,
    )
    assert resolved.status_code == 200
    closed = client.post(
        f"/clarifications/{seeded['clarification']['id']}/close",
        json={"note": "Answer accepted."},
        headers=headers,
    )
    assert closed.status_code == 200
    assert client.post(
        f"/packages/{package_id}/technical-lock", headers=headers
    ).status_code == 200
    assert client.post(
        f"/packages/{package_id}/commercial-open", headers=headers
    ).status_code == 200


def test_cross_tenant_reads_blocked() -> None:
    tenant_a = _seed_tenant("alice@example.com", "Org Alpha")
    tenant_b = _seed_tenant("bob@example.com", "Org Beta")
    attacker = tenant_b["headers"]
    package_id = tenant_a["package"]["id"]
    document_id = tenant_a["document"]["id"]

    reads = [
        f"/packages/{package_id}/rfq",
        f"/packages/{package_id}/offers",
        f"/packages/{package_id}/comparison",
        f"/packages/{package_id}/evidence",
        f"/documents/{document_id}",
    ]
    for path in reads:
        response = client.get(path, headers=attacker)
        assert response.status_code == 404, f"{path} -> {response.status_code}"

    # Cross-tenant responses are indistinguishable from nonexistent resources.
    missing = client.get("/packages/999999/rfq", headers=attacker)
    forbidden = client.get(f"/packages/{package_id}/rfq", headers=attacker)
    assert missing.status_code == forbidden.status_code == 404
    assert missing.json()["detail"] == forbidden.json()["detail"]


def test_cross_tenant_mutations_blocked() -> None:
    tenant_a = _seed_tenant("alice@example.com", "Org Alpha")
    tenant_b = _seed_tenant("bob@example.com", "Org Beta")
    attacker = tenant_b["headers"]
    package_id = tenant_a["package"]["id"]
    offer_id = tenant_a["offer"]["id"]
    deviation_id = tenant_a["deviation"]["id"]
    clarification_id = tenant_a["clarification"]["id"]

    mutations = [
        (
            "POST",
            f"/packages/{package_id}/offers",
            {"vendor_name": "Intruder"},
        ),
        ("POST", f"/offers/{offer_id}/revisions", {"technical_revision": "R9"}),
        (
            "POST",
            f"/offers/{offer_id}/claims",
            {"parameter": "Rated voltage", "value": "415 V"},
        ),
        (
            "POST",
            f"/offers/{offer_id}/technical-status",
            {"status": "REJECTED"},
        ),
        (
            "POST",
            f"/offers/{offer_id}/deviations",
            {"parameter": "Torque", "severity": "MINOR", "description": "Injected."},
        ),
        (
            "POST",
            f"/offers/{offer_id}/clarifications",
            {"question": "Injected question?"},
        ),
        ("POST", f"/deviations/{deviation_id}/resolve", {"note": "Injected resolution."}),
        ("POST", f"/clarifications/{clarification_id}/close", {"note": "Injected closure."}),
        ("POST", f"/packages/{package_id}/technical-lock", {}),
        ("POST", f"/packages/{package_id}/commercial-open", {}),
    ]
    for method, path, payload in mutations:
        response = client.request(method, path, json=payload, headers=attacker)
        assert response.status_code == 404, f"{method} {path} -> {response.status_code}"

    upload = client.post(
        f"/offers/{offer_id}/documents",
        files={"file": ("intruder.txt", b"tampered", "text/plain")},
        headers=attacker,
    )
    assert upload.status_code == 404

    # The victim's data is untouched.
    victim = tenant_a["headers"]
    assert (
        client.get(f"/documents/{tenant_a['document']['id']}", headers=victim).status_code
        == 200
    )
    package = client.get(f"/packages/{package_id}/offers", headers=victim)
    assert package.status_code == 200
    assert len(package.json()) == 1


def test_inactive_user_cannot_login_or_keep_using_a_session() -> None:
    headers = _account("inactive@example.com")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "inactive@example.com"))
        assert user is not None
        user.is_active = False
        db.commit()

    login = client.post(
        "/auth/login",
        json={"email": "inactive@example.com", "password": PASSWORD},
    )
    assert login.status_code == 401

    # The already-issued bearer token stops resolving immediately.
    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 401
    assert "WWW-Authenticate" in me.headers


def test_expired_session_is_rejected() -> None:
    headers = _account("expired@example.com")
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "expired@example.com"))
        assert user is not None
        stored = db.scalar(
            select(AuthSession).where(AuthSession.user_id == user.id)
        )
        assert stored is not None
        stored.expires_at = datetime.now(UTC) - timedelta(seconds=1)
        db.commit()

    me = client.get("/auth/me", headers=headers)
    assert me.status_code == 401
    assert me.json()["detail"] == "session expired"


def test_extended_cross_tenant_reads_blocked() -> None:
    tenant_a = _seed_tenant("alice@example.com", "Org Alpha")
    tenant_b = _seed_tenant("bob@example.com", "Org Beta")
    attacker = tenant_b["headers"]
    package_id = tenant_a["package"]["id"]
    organization_id = tenant_a["organization"]["id"]

    reads = [
        f"/packages/{package_id}/assets",
        f"/packages/{package_id}/lifecycle-events",
        f"/packages/{package_id}/lifecycle-costs",
        f"/packages/{package_id}/lifecycle-intelligence",
        f"/packages/{package_id}/workflow",
        f"/packages/{package_id}/decision",
        f"/packages/{package_id}/audit",
        f"/packages/{package_id}/decision-support",
        f"/packages/{package_id}/commercial-comparison",
        f"/packages/{package_id}/technical-evaluation",
        f"/packages/{package_id}/evaluation-weighting",
        f"/packages/{package_id}/integrated-evaluation",
        f"/packages/{package_id}/engineering-decision-summary",
        f"/packages/{package_id}/report",
        f"/packages/{package_id}/report/markdown",
        f"/organizations/{organization_id}/assets",
        f"/organizations/{organization_id}/lifecycle-events",
        f"/organizations/{organization_id}/lifecycle-cost-summary",
        f"/organizations/{organization_id}/subscription",
        f"/organizations/{organization_id}/usage",
        f"/organizations/{organization_id}/usage/reconciliation",
        f"/organizations/{organization_id}/billing/webhooks",
    ]
    for path in reads:
        response = client.get(path, headers=attacker)
        assert response.status_code == 404, f"GET {path} -> {response.status_code}"

    # Indistinguishable from a nonexistent resource.
    missing = client.get("/organizations/999999/subscription", headers=attacker)
    forbidden = client.get(
        f"/organizations/{organization_id}/subscription", headers=attacker
    )
    assert missing.status_code == forbidden.status_code == 404
    assert missing.json()["detail"] == forbidden.json()["detail"]


def test_extended_cross_tenant_mutations_blocked() -> None:
    tenant_a = _seed_tenant("alice@example.com", "Org Alpha")
    tenant_b = _seed_tenant("bob@example.com", "Org Beta")
    attacker = tenant_b["headers"]
    package_id = tenant_a["package"]["id"]
    organization_id = tenant_a["organization"]["id"]

    mutations: list[tuple[str, str, dict]] = [
        (
            "POST",
            f"/packages/{package_id}/assets",
            {"asset_id": "X-INTRUDER"},
        ),
        (
            "POST",
            f"/packages/{package_id}/lifecycle-events",
            {
                "asset_id": "X-INTRUDER",
                "event_type": "INSTALLATION",
                "event_date": "2026-01-01T00:00:00",
                "description": "Injected lifecycle event.",
            },
        ),
        (
            "POST",
            f"/packages/{package_id}/lifecycle-costs",
            {
                "asset_id": "X-INTRUDER",
                "cost_type": "MAINTENANCE",
                "amount": 1.0,
                "currency": "USD",
                "cost_date": "2026-01-01T00:00:00",
                "description": "Injected lifecycle cost.",
            },
        ),
        (
            "PUT",
            f"/packages/{package_id}/evaluation-weighting",
            {"technical_weight": 100, "commercial_weight": 0},
        ),
        (
            "PUT",
            f"/organizations/{organization_id}/subscription",
            {"plan_key": "STARTER", "status": "CANCELED"},
        ),
        (
            "POST",
            f"/organizations/{organization_id}/usage",
            {"metric": "vendor_offers", "quantity": 1},
        ),
        ("POST", f"/organizations/{organization_id}/subscription/rollover", {}),
    ]
    for method, path, payload in mutations:
        response = client.request(method, path, json=payload, headers=attacker)
        assert response.status_code == 404, f"{method} {path} -> {response.status_code}"

    # The batch ingestion gate runs before any payload parsing.
    batch = client.post(
        f"/packages/{package_id}/quotations/batch",
        data={"entries": '[{"vendor_name": "Intruder", "price": "1", "currency": "USD"}]'},
        files={"files": ("intruder.txt", b"tampered", "text/plain")},
        headers=attacker,
    )
    assert batch.status_code == 404

    # The victim's organization state is untouched.
    victim = tenant_a["headers"]
    subscription = client.get(
        f"/organizations/{organization_id}/subscription", headers=victim
    )
    assert subscription.status_code == 200
    assert subscription.json()["status"] == "ACTIVE"
    assert client.get(f"/packages/{package_id}/assets", headers=victim).status_code == 200


def test_remaining_offer_scoped_cross_tenant_mutations_blocked() -> None:
    """P4-AUTH-03 sweep completion: the offer mutations the sweeps skipped.

    `technical-resubmission` (multipart), `technical-clarification-request`,
    and `clarifications/{id}/answer` are the only path-parameter endpoints not
    covered by the bulk sweeps above. Foreign identifiers must yield the same
    indistinguishable 404 and leave the victim's data untouched.
    """
    tenant_a = _seed_tenant("alice@example.com", "Org Alpha")
    tenant_b = _seed_tenant("bob@example.com", "Org Beta")
    attacker = tenant_b["headers"]
    victim = tenant_a["headers"]
    package_id = tenant_a["package"]["id"]
    offer_id = tenant_a["offer"]["id"]
    clarification_id = tenant_a["clarification"]["id"]

    clarification_request = client.post(
        f"/offers/{offer_id}/technical-clarification-request", headers=attacker
    )
    assert clarification_request.status_code == 404, clarification_request.text

    resubmission = client.post(
        f"/offers/{offer_id}/technical-resubmission",
        data={"technical_revision": "tampered-revision"},
        files={"file": ("intruder.txt", b"tampered", "text/plain")},
        headers=attacker,
    )
    assert resubmission.status_code == 404, resubmission.text

    answered = client.post(
        f"/clarifications/{clarification_id}/answer",
        json={"response": "Malicious answer."},
        headers=attacker,
    )
    assert answered.status_code == 404, answered.text

    # A foreign object is indistinguishable from a nonexistent one.
    missing = client.post(
        "/offers/999999/technical-clarification-request", headers=attacker
    )
    assert missing.status_code == 404
    assert missing.json()["detail"] == clarification_request.json()["detail"]

    # The victim's package still has exactly one untouched offer.
    offers = client.get(f"/packages/{package_id}/offers", headers=victim)
    assert offers.status_code == 200
    assert len(offers.json()) == 1


def test_cross_tenant_clarification_revision_decision_reads_blocked() -> None:
    """Offer-scoped issue reads and procurement memory stay tenant-private."""
    tenant_a = _seed_tenant("alice@example.com", "Org Alpha")
    tenant_b = _seed_tenant("bob@example.com", "Org Beta")
    attacker = tenant_b["headers"]
    package_id = tenant_a["package"]["id"]
    offer_id = tenant_a["offer"]["id"]
    organization_id = tenant_a["organization"]["id"]

    project_id = tenant_a["project"]["id"]
    reads = [
        f"/offers/{offer_id}/clarifications",
        f"/offers/{offer_id}/deviations",
        f"/offers/{offer_id}/technical-clarification-package",
        f"/packages/{package_id}/memory",
        f"/organizations/{organization_id}/procurement-memory",
        f"/organizations/{organization_id}/procurement-memory/products",
        f"/projects?organization_id={organization_id}",
        f"/packages?project_id={project_id}",
    ]
    for path in reads:
        response = client.get(path, headers=attacker)
        assert response.status_code == 404, f"GET {path} -> {response.status_code}"

        # Indistinguishable from a nonexistent resource.
        missing = client.get(
            path.replace(str(offer_id), "999999")
            .replace(str(package_id), "999999")
            .replace(str(organization_id), "999999")
            .replace(str(project_id), "999999"),
            headers=attacker,
        )
        assert missing.status_code == 404, path
        assert missing.json()["detail"] == response.json()["detail"], path

    # Same-tenant access proves the 404s above are authorization, not missing routes.
    victim = tenant_a["headers"]
    for path in (
        f"/offers/{offer_id}/clarifications",
        f"/offers/{offer_id}/deviations",
        f"/packages/{package_id}/memory",
        f"/organizations/{organization_id}/procurement-memory",
        f"/organizations/{organization_id}/procurement-memory/products",
        f"/projects?organization_id={organization_id}",
        f"/packages?project_id={project_id}",
    ):
        assert client.get(path, headers=victim).status_code == 200, path
    # Listings only ever contain the caller's own tenant objects.
    own_projects = client.get(f"/projects?organization_id={organization_id}", headers=victim)
    assert [row["id"] for row in own_projects.json()] == [project_id]
    own_packages = client.get(f"/packages?project_id={project_id}", headers=victim)
    assert [row["id"] for row in own_packages.json()] == [package_id]
    # The seeded quotation already answers the only requirement, so the
    # clarification preview has no gaps; anything but 404 proves access.
    preview = client.get(
        f"/offers/{offer_id}/technical-clarification-package", headers=victim
    )
    assert preview.status_code != 404


def test_cross_tenant_clarification_revision_decision_writes_blocked() -> None:
    """Answer/clarify/resubmit/commercial/decision writes cannot cross tenants."""
    tenant_a = _seed_tenant("alice@example.com", "Org Alpha")
    tenant_b = _seed_tenant("bob@example.com", "Org Beta")
    attacker = tenant_b["headers"]
    package_id = tenant_a["package"]["id"]
    offer_id = tenant_a["offer"]["id"]
    clarification_id = tenant_a["clarification"]["id"]

    writes: list[tuple[str, str, dict | None]] = [
        ("POST", f"/offers/{offer_id}/technical-clarification-request", None),
        ("POST", f"/offers/{offer_id}/commercial-status", {"status": "OPEN"}),
        ("POST", f"/clarifications/{clarification_id}/answer", {"response": "Injected."}),
        (
            "POST",
            f"/packages/{package_id}/decision",
            {"selected_offer_id": offer_id, "rationale": "Injected award."},
        ),
        (
            "POST",
            f"/packages/{package_id}/rfq-revisions",
            {
                "reason": "Injected baseline change.",
                "requirements": [
                    {"tag": "R-01", "parameter": "Rated voltage", "required_value": "690 V"}
                ],
            },
        ),
    ]
    for method, path, payload in writes:
        response = client.request(method, path, json=payload, headers=attacker)
        assert response.status_code == 404, f"{method} {path} -> {response.status_code}"

    resubmission = client.post(
        f"/offers/{offer_id}/technical-resubmission",
        data={"technical_revision": "R2"},
        files={"file": ("intruder.txt", b"Rated voltage: 690 V", "text/plain")},
        headers=attacker,
    )
    assert resubmission.status_code == 404

    # The victim's workflow state is completely untouched.
    victim = tenant_a["headers"]
    clarifications = client.get(f"/offers/{offer_id}/clarifications", headers=victim)
    assert clarifications.status_code == 200
    assert len(clarifications.json()) == 1
    assert clarifications.json()[0]["id"] == clarification_id
    assert clarifications.json()[0]["status"] == "ANSWERED"
    assert clarifications.json()[0]["response"] == "415 V"

    assert client.get(f"/packages/{package_id}/decision", headers=victim).status_code == 404

    offers = client.get(f"/packages/{package_id}/offers", headers=victim)
    assert offers.status_code == 200
    assert len(offers.json()) == 1
    assert offers.json()[0]["id"] == offer_id
    assert offers.json()[0]["technical_status"] == "PENDING"
    assert offers.json()[0]["commercial_status"] == "LOCKED"

    rfq = client.get(f"/packages/{package_id}/rfq", headers=victim)
    assert rfq.status_code == 200
    assert rfq.json()["requirements"][0]["required_value"] == "415 V"


def test_unauthenticated_clarification_revision_decision_routes_rejected() -> None:
    """Every workflow/matrix route answers 401 with WWW-Authenticate when anonymous."""
    seeded = _seed_tenant("dave@example.com", "Org D")
    package_id = seeded["package"]["id"]
    offer_id = seeded["offer"]["id"]
    organization_id = seeded["organization"]["id"]
    protected: list[tuple[str, str, dict | None]] = [
        ("GET", f"/offers/{offer_id}/clarifications", None),
        ("GET", f"/offers/{offer_id}/deviations", None),
        ("GET", f"/offers/{offer_id}/technical-clarification-package", None),
        ("GET", f"/packages/{package_id}/memory", None),
        ("GET", f"/organizations/{organization_id}/procurement-memory", None),
        ("GET", f"/organizations/{organization_id}/procurement-memory/products", None),
        ("GET", f"/projects?organization_id={organization_id}", None),
        ("GET", f"/packages?project_id={seeded['project']['id']}", None),
        ("POST", f"/offers/{offer_id}/technical-clarification-request", None),
        ("POST", f"/offers/{offer_id}/commercial-status", {"status": "OPEN"}),
        (
            "POST",
            f"/clarifications/{seeded['clarification']['id']}/answer",
            {"response": "Anonymous injection."},
        ),
        (
            "POST",
            f"/packages/{package_id}/decision",
            {"selected_offer_id": offer_id, "rationale": "Anonymous award."},
        ),
        (
            "POST",
            f"/packages/{package_id}/rfq-revisions",
            {
                "reason": "Anonymous baseline change.",
                "requirements": [
                    {"tag": "R-01", "parameter": "Rated voltage", "required_value": "690 V"}
                ],
            },
        ),
    ]
    for method, path, payload in protected:
        response = client.request(method, path, json=payload)
        assert response.status_code == 401, f"{method} {path} -> {response.status_code}"
        assert "WWW-Authenticate" in response.headers, path

    anonymous_resubmission = client.post(
        f"/offers/{offer_id}/technical-resubmission",
        data={"technical_revision": "R2"},
        files={"file": ("anon.txt", b"Rated voltage: 690 V", "text/plain")},
    )
    assert anonymous_resubmission.status_code == 401
    assert "WWW-Authenticate" in anonymous_resubmission.headers


def test_registration_attempts_are_rate_limited_per_account_and_ip(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_REGISTRATION_EMAIL_MAX_FAILURES", "2")
    monkeypatch.setenv("INDUSTRIAL_RFQ_REGISTRATION_IP_MAX_FAILURES", "3")
    monkeypatch.setenv("INDUSTRIAL_RFQ_RATE_LIMIT_WINDOW_SECONDS", "300")
    _account("existing@example.com")

    for _ in range(2):
        failed = client.post(
            "/auth/register",
            json={"email": "existing@example.com", "password": PASSWORD},
        )
        assert failed.status_code == 409

    blocked = client.post(
        "/auth/register",
        json={"email": "existing@example.com", "password": PASSWORD},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers

    ratelimit.clear()
    for index in range(3):
        failed = client.post(
            "/auth/register",
            json={"email": f"not-an-email-{index}", "password": PASSWORD},
        )
        assert failed.status_code == 422

    refused = client.post(
        "/auth/register",
        json={"email": "fourth-invalid", "password": PASSWORD},
    )
    assert refused.status_code == 429


def test_failed_login_attempts_are_rate_limited_per_account(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_LOGIN_EMAIL_MAX_FAILURES", "3")
    _account("brute@example.com")

    for _ in range(3):
        failed = client.post(
            "/auth/login",
            json={"email": "brute@example.com", "password": "wrong-pass"},
        )
        assert failed.status_code == 401

    # Once the failure budget is exhausted, even the correct password is refused.
    blocked = client.post(
        "/auth/login",
        json={"email": "brute@example.com", "password": PASSWORD},
    )
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers


def test_rate_limit_is_keyed_per_account_not_globally(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_LOGIN_EMAIL_MAX_FAILURES", "2")
    _account("blocked@example.com")
    for _ in range(2):
        client.post(
            "/auth/login",
            json={"email": "blocked@example.com", "password": "wrong-pass"},
        )

    blocked = client.post(
        "/auth/login",
        json={"email": "blocked@example.com", "password": PASSWORD},
    )
    assert blocked.status_code == 429

    # A different account on the same client is unaffected.
    _account("healthy@example.com")
    healthy = client.post(
        "/auth/login",
        json={"email": "healthy@example.com", "password": PASSWORD},
    )
    assert healthy.status_code == 200


def test_successful_login_resets_the_failure_counter(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_LOGIN_EMAIL_MAX_FAILURES", "3")
    _account("reset@example.com")
    for _ in range(2):
        client.post(
            "/auth/login",
            json={"email": "reset@example.com", "password": "wrong-pass"},
        )
    ok = client.post(
        "/auth/login",
        json={"email": "reset@example.com", "password": PASSWORD},
    )
    assert ok.status_code == 200

    # The budget starts fresh after a successful authentication.
    for _ in range(2):
        again = client.post(
            "/auth/login",
            json={"email": "reset@example.com", "password": "wrong-pass"},
        )
        assert again.status_code == 401


def test_ip_failure_budget_blocks_password_spraying(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_LOGIN_IP_MAX_FAILURES", "3")
    _account("spray-valid@example.com")

    # Spray many distinct addresses from one source.
    for index in range(3):
        sprayed = client.post(
            "/auth/login",
            json={"email": f"spray-{index}@example.com", "password": "wrong-pass"},
        )
        assert sprayed.status_code == 401

    # Same source, valid credentials: further attempts are refused outright.
    refused = client.post(
        "/auth/login",
        json={"email": "spray-valid@example.com", "password": PASSWORD},
    )
    assert refused.status_code == 429


def test_login_block_expires_with_the_window(monkeypatch) -> None:
    monkeypatch.setenv("INDUSTRIAL_RFQ_LOGIN_EMAIL_MAX_FAILURES", "2")
    monkeypatch.setenv("INDUSTRIAL_RFQ_RATE_LIMIT_WINDOW_SECONDS", "0")
    _account("window@example.com")
    for _ in range(3):
        attempt = client.post(
            "/auth/login",
            json={"email": "window@example.com", "password": "wrong-pass"},
        )
        assert attempt.status_code == 401


def test_successful_login_purges_expired_sessions() -> None:
    headers = _account("purge@example.com")
    assert headers
    with SessionLocal() as db:
        user = db.scalar(select(User).where(User.email == "purge@example.com"))
        assert user is not None
        user_id = user.id
        db.add(
            AuthSession(
                user_id=user_id,
                token_hash="expired-token-digest",
                expires_at=datetime.now(UTC) - timedelta(hours=1),
            )
        )
        db.commit()

    login = client.post(
        "/auth/login",
        json={"email": "purge@example.com", "password": PASSWORD},
    )
    assert login.status_code == 200

    with SessionLocal() as db:
        remaining = list(
            db.scalars(select(AuthSession).where(AuthSession.user_id == user_id)).all()
        )
    assert all(row.token_hash != "expired-token-digest" for row in remaining)
    assert len(remaining) == 2  # the two live sessions; the expired row is purged


def test_client_supplied_organization_id_cannot_switch_tenant() -> None:
    tenant_a = _seed_tenant("alice@example.com", "Org Alpha")
    tenant_b = _seed_tenant("bob@example.com", "Org Beta")

    # Organization B's user points their project payload at organization A.
    project = client.post(
        "/projects",
        json={"organization_id": tenant_a["organization"]["id"], "name": "Trojan Project"},
        headers=tenant_b["headers"],
    )
    assert project.status_code == 404

    package = client.post(
        "/packages",
        json={
            "project_id": tenant_a["project"]["id"],
            "name": "Trojan Package",
            "category": "MOTOR",
            "mode": "STANDARD",
        },
        headers=tenant_b["headers"],
    )
    assert package.status_code == 404

    # The attacker's own resources stay in their own organization.
    own_project = client.post(
        "/projects",
        json={"organization_id": tenant_b["organization"]["id"], "name": "Beta Project 2"},
        headers=tenant_b["headers"],
    )
    assert own_project.status_code == 201

    # Organization A's data still belongs to A only.
    alpha_projects = client.get(
        f"/packages/{tenant_a['package']['id']}/rfq", headers=tenant_b["headers"]
    )
    assert alpha_projects.status_code == 404
