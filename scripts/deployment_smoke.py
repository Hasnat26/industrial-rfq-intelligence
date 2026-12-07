from __future__ import annotations

import argparse
import json
import sys
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

SYNTHETIC_PASSWORD = "P6-Synthetic-Password-Only"


class SmokeError(RuntimeError):
    pass


def is_loopback_url(base_url: str) -> bool:
    parsed = urlparse(base_url)
    if parsed.username is not None or parsed.password is not None:
        return False
    if parsed.scheme not in {"http", "https"}:
        return False
    hostname = parsed.hostname
    return hostname in {"127.0.0.1", "localhost", "::1"}


def _safe_target_url(base_url: str) -> str:
    parsed = urlparse(base_url)
    hostname = parsed.hostname
    if hostname is None:
        return "loopback"
    if ":" in hostname and not hostname.startswith("["):
        hostname = f"[{hostname}]"
    if parsed.port is not None:
        return f"{parsed.scheme}://{hostname}:{parsed.port}"
    return f"{parsed.scheme}://{hostname}"


def _expect(
    response: httpx.Response,
    expected: int,
    step: str,
) -> dict[str, Any]:
    if response.status_code != expected:
        raise SmokeError(
            f"{step} failed: expected HTTP {expected}, received HTTP "
            f"{response.status_code}"
        )
    try:
        payload = response.json()
    except json.JSONDecodeError:
        payload = {}
    if not isinstance(payload, dict):
        raise SmokeError(f"{step} returned a non-object JSON response")
    return payload


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _register_and_login(
    client: httpx.Client,
    run_id: str,
    tenant: str,
) -> tuple[dict[str, str], str]:
    email = f"p6-{tenant}-{run_id}@example.invalid"
    response = client.post(
        "/auth/register",
        json={"email": email, "password": SYNTHETIC_PASSWORD},
    )
    _expect(response, 201, f"{tenant} registration")

    response = client.post(
        "/auth/login",
        json={"email": email, "password": SYNTHETIC_PASSWORD},
    )
    login = _expect(response, 200, f"{tenant} login")
    token = str(login["access_token"])
    return _headers(token), email


def run_local_saas_smoke(
    base_url: str = "http://127.0.0.1:8000",
    *,
    transport: httpx.BaseTransport | None = None,
    timeout: float = 10.0,
) -> dict[str, Any]:
    parsed = urlparse(base_url)
    if parsed.username is not None or parsed.password is not None:
        raise SmokeError("deployment smoke URL must not contain credentials")
    if not is_loopback_url(base_url):
        raise SmokeError("deployment smoke is loopback-only; remote URLs are prohibited")

    base_url = _safe_target_url(base_url)
    run_id = uuid.uuid4().hex[:10]
    evidence: dict[str, Any] = {
        "status": "FAIL",
        "target": base_url,
        "run_id": run_id,
        "synthetic": True,
        "health": {"status": "FAIL"},
        "readiness": {"status": "FAIL"},
        "workflow": {"status": "FAIL"},
        "tenant_isolation": {"status": "FAIL"},
    }

    client_kwargs: dict[str, Any] = {
        "base_url": base_url,
        "timeout": timeout,
    }
    if transport is not None:
        client_kwargs["transport"] = transport

    try:
        with httpx.Client(**client_kwargs) as client:
            health = client.get("/health")
            health_payload = _expect(health, 200, "health")
            if (
                health_payload.get("status") != "ok"
                or health_payload.get("service") != "industrial-rfq-intelligence"
            ):
                raise SmokeError("health returned an unexpected response")
            evidence["health"] = {"status": "PASS", "http_status": 200}

            ready = client.get("/ready")
            ready_payload = _expect(ready, 200, "readiness")
            if (
                ready_payload.get("status") != "ready"
                or ready_payload.get("database") != "ok"
            ):
                raise SmokeError("readiness returned an unexpected response")
            evidence["readiness"] = {"status": "PASS", "http_status": 200}

            headers_a, _email_a = _register_and_login(client, run_id, "a")
            headers_b, _email_b = _register_and_login(client, run_id, "b")

            org_a = client.post(
                "/organizations",
                headers=headers_a,
                json={"name": f"P6 Smoke Tenant A {run_id}"},
            )
            org_a_payload = _expect(org_a, 201, "tenant A organization")
            org_a_id = int(org_a_payload["id"])

            project_a = client.post(
                "/projects",
                headers=headers_a,
                json={
                    "organization_id": org_a_id,
                    "name": f"P6 Smoke Project {run_id}",
                },
            )
            project_a_payload = _expect(project_a, 201, "tenant A project")

            package_a = client.post(
                "/packages",
                headers=headers_a,
                json={
                    "project_id": int(project_a_payload["id"]),
                    "name": "P6 Synthetic Motor Package",
                    "category": "MOTOR",
                    "mode": "PROJECT_EPC",
                    "requirements": [
                        {
                            "tag": "R-01",
                            "parameter": "Rated voltage",
                            "required_value": "415 V",
                        }
                    ],
                },
            )
            package_a_payload = _expect(package_a, 201, "tenant A package")
            package_a_id = int(package_a_payload["id"])

            offer_a = client.post(
                f"/packages/{package_a_id}/offers",
                headers=headers_a,
                json={
                    "vendor_name": "Synthetic Vendor",
                    "technical_revision": "R1",
                    "price": "1000",
                    "currency": "USD",
                    "lead_time": "10 weeks",
                    "warranty": "24 months",
                },
            )
            offer_a_payload = _expect(offer_a, 201, "tenant A offer")
            offer_a_id = int(offer_a_payload["id"])

            claim_a = client.post(
                f"/offers/{offer_a_id}/claims",
                headers=headers_a,
                json={
                    "parameter": "Rated voltage",
                    "value": "415 V",
                    "evidence": "Synthetic quotation page 1",
                    "claim_status": "VERIFIED",
                },
            )
            _expect(claim_a, 201, "tenant A claim")

            evidence_response = client.get(
                f"/packages/{package_a_id}/evidence",
                headers=headers_a,
            )
            _expect(evidence_response, 200, "tenant A evidence")

            report_response = client.get(
                f"/packages/{package_a_id}/report/markdown",
                headers=headers_a,
            )
            if report_response.status_code != 200:
                raise SmokeError(
                    "tenant A Markdown report failed: expected HTTP 200, "
                    f"received HTTP {report_response.status_code}"
                )
            report_text = report_response.text
            if not report_text.strip():
                raise SmokeError("tenant A Markdown report was empty")

            evidence["workflow"] = {
                "status": "PASS",
                "organization": org_a_id,
                "project": int(project_a_payload["id"]),
                "package": package_a_id,
                "offer": offer_a_id,
                "evidence_http_status": 200,
                "report_http_status": 200,
            }

            foreign_rfq = client.get(
                f"/packages/{package_a_id}/rfq",
                headers=headers_b,
            )
            if foreign_rfq.status_code != 404:
                raise SmokeError(
                    "cross-tenant package read was not denied: "
                    f"received HTTP {foreign_rfq.status_code}"
                )

            foreign_offers = client.get(
                f"/packages/{package_a_id}/offers",
                headers=headers_b,
            )
            if foreign_offers.status_code != 404:
                raise SmokeError(
                    "cross-tenant offers read was not denied: "
                    f"received HTTP {foreign_offers.status_code}"
                )

            evidence["tenant_isolation"] = {
                "status": "PASS",
                "foreign_rfq_http_status": 404,
                "foreign_offers_http_status": 404,
            }
            evidence["status"] = "PASS"
            return evidence
    except (httpx.HTTPError, SmokeError) as exc:
        evidence["error"] = str(exc)
        evidence["status"] = "FAIL"
        return evidence


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run a synthetic local SaaS deployment smoke test"
    )
    parser.add_argument(
        "--base-url",
        default="http://127.0.0.1:8000",
        help="Loopback-only SaaS base URL",
    )
    parser.add_argument(
        "--evidence-out",
        type=Path,
        help="Optional sanitized JSON evidence output path",
    )
    args = parser.parse_args(argv)

    try:
        result = run_local_saas_smoke(args.base_url)
    except SmokeError as exc:
        print(json.dumps({"status": "FAIL", "error": str(exc)}, indent=2))
        return 2

    rendered = json.dumps(result, indent=2)
    print(rendered)
    if args.evidence_out is not None:
        args.evidence_out.parent.mkdir(parents=True, exist_ok=True)
        args.evidence_out.write_text(rendered + "\n", encoding="utf-8")

    return 0 if result["status"] == "PASS" else 1


if __name__ == "__main__":
    sys.exit(main())
