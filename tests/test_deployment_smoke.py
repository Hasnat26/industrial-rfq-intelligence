from __future__ import annotations

import httpx
import pytest

from scripts.deployment_smoke import (
    SmokeError,
    is_loopback_url,
    run_local_saas_smoke,
)


def test_is_loopback_url_accepts_only_loopback_hosts() -> None:
    assert is_loopback_url("http://127.0.0.1:8000")
    assert is_loopback_url("http://localhost:8000")
    assert is_loopback_url("http://[::1]:8000")
    assert not is_loopback_url("https://example.com")


def test_run_local_saas_smoke_refuses_remote_urls() -> None:
    with pytest.raises(SmokeError, match="loopback"):
        run_local_saas_smoke("https://example.com")


def test_run_local_saas_smoke_passes_local_mock_workflow() -> None:
    state: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        method = request.method
        path = request.url.path

        if method == "GET" and path == "/health":
            return httpx.Response(200, json={"status": "ok", "service": "industrial-rfq-intelligence"})
        if method == "GET" and path == "/ready":
            return httpx.Response(200, json={"status": "ready", "database": "ok"})
        if method == "POST" and path == "/auth/register":
            payload = __import__("json").loads(request.content)
            email = payload["email"]
            state[email] = True
            return httpx.Response(201, json={"id": len(state)})
        if method == "POST" and path == "/auth/login":
            payload = __import__("json").loads(request.content)
            email = payload["email"]
            return httpx.Response(
                200,
                json={
                    "access_token": f"synthetic-token-for-{email}",
                    "user": {"id": 1, "email": email},
                },
            )
        if method == "POST" and path == "/organizations":
            name = __import__("json").loads(request.content)["name"]
            if name.endswith("B"):
                org_id = 202
            else:
                org_id = 101
            return httpx.Response(201, json={"id": org_id, "name": name})
        if method == "POST" and path == "/projects":
            payload = __import__("json").loads(request.content)
            return httpx.Response(
                201,
                json={
                    "id": payload["organization_id"] + 1,
                    "name": payload["name"],
                    "organization_id": payload["organization_id"],
                },
            )
        if method == "POST" and path == "/packages":
            payload = __import__("json").loads(request.content)
            return httpx.Response(
                201,
                json={"id": 301, "project_id": payload["project_id"], "name": payload["name"]},
            )
        if method == "POST" and path.endswith("/offers"):
            return httpx.Response(201, json={"id": 401, "vendor_name": "Synthetic Vendor"})
        if method == "POST" and path.endswith("/claims"):
            return httpx.Response(201, json={"id": 501})
        if method == "GET" and path.endswith("/evidence"):
            return httpx.Response(200, json={"technical_claims": [], "commercial_claims": []})
        if method == "GET" and path.endswith("/report/markdown"):
            return httpx.Response(200, text="# Synthetic P6.2 Smoke Report\n")
        if method == "GET" and path == "/packages/301/rfq":
            authorization = request.headers.get("Authorization", "")
            if authorization == "Bearer synthetic-token-for-p6-a@example.invalid":
                return httpx.Response(200, json={"requirements": []})
            return httpx.Response(404, json={"detail": "package not found"})
        return httpx.Response(404, json={"detail": "unexpected test request", "path": path})

    transport = httpx.MockTransport(handler)
    result = run_local_saas_smoke("http://127.0.0.1:8000", transport=transport)

    assert result["status"] == "PASS"
    assert result["health"]["status"] == "PASS"
    assert result["readiness"]["status"] == "PASS"
    assert result["tenant_isolation"]["status"] == "PASS"
    assert result["workflow"]["status"] == "PASS"
    assert "access_token" not in repr(result)
