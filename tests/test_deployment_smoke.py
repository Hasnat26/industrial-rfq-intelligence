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


@pytest.mark.parametrize(
    "credential_url",
    [
        "http://user:password@127.0.0.1:8000",
        "http://token@localhost:8000",
    ],
)
def test_run_local_saas_smoke_rejects_credential_urls(
    credential_url: str,
) -> None:
    with pytest.raises(SmokeError) as exc_info:
        run_local_saas_smoke(credential_url)

    message = str(exc_info.value)
    assert "credential" in message.lower()
    assert "user" not in message.lower()
    assert "password" not in message.lower()
    assert credential_url not in message


def test_smoke_evidence_omits_url_path_and_query() -> None:
    transport, _tenant_tokens = _mock_smoke_transport(
        tenant_isolation_enforced=True
    )
    result = run_local_saas_smoke(
        "http://127.0.0.1:8000/private/path?token=sensitive",
        transport=transport,
    )

    assert result["target"] == "http://127.0.0.1:8000"
    assert "sensitive" not in repr(result)


def _mock_smoke_transport(
    *,
    tenant_isolation_enforced: bool = True,
) -> tuple[httpx.MockTransport, dict[str, str]]:
    state: dict[str, object] = {}
    tenant_tokens: dict[str, str] = {}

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
            tenant = "a" if "-a-" in email else "b"
            token = f"synthetic-token-for-{tenant}-{email}"
            tenant_tokens[tenant] = token
            return httpx.Response(
                200,
                json={
                    "access_token": token,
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
            if tenant_isolation_enforced and authorization == f"Bearer {tenant_tokens['a']}":
                return httpx.Response(200, json={"requirements": []})
            if tenant_isolation_enforced:
                return httpx.Response(404, json={"detail": "package not found"})
            if authorization == f"Bearer {tenant_tokens['a']}":
                return httpx.Response(200, json={"requirements": []})
            if authorization == f"Bearer {tenant_tokens['b']}":
                return httpx.Response(200, json={"requirements": []})
            return httpx.Response(404, json={"detail": "package not found"})
        return httpx.Response(404, json={"detail": "unexpected test request", "path": path})

    return httpx.MockTransport(handler), tenant_tokens


def test_run_local_saas_smoke_passes_local_mock_workflow() -> None:
    transport, tenant_tokens = _mock_smoke_transport(tenant_isolation_enforced=True)
    result = run_local_saas_smoke("http://127.0.0.1:8000", transport=transport)

    assert result["status"] == "PASS"
    assert result["health"]["status"] == "PASS"
    assert result["readiness"]["status"] == "PASS"
    assert result["tenant_isolation"]["status"] == "PASS"
    assert result["workflow"]["status"] == "PASS"
    assert "access_token" not in repr(result)
    assert tenant_tokens["a"]
    assert tenant_tokens["b"]

    with httpx.Client(
        base_url="http://127.0.0.1:8000",
        transport=transport,
    ) as client:
        tenant_a_response = client.get(
            "/packages/301/rfq",
            headers={"Authorization": f"Bearer {tenant_tokens['a']}"},
        )
        tenant_b_response = client.get(
            "/packages/301/rfq",
            headers={"Authorization": f"Bearer {tenant_tokens['b']}"},
        )

    assert tenant_a_response.status_code == 200
    assert tenant_b_response.status_code == 404


def test_tenant_isolation_mock_rejects_cross_tenant_access() -> None:
    transport, _tenant_tokens = _mock_smoke_transport(
        tenant_isolation_enforced=False
    )
    result = run_local_saas_smoke("http://127.0.0.1:8000", transport=transport)

    assert result["status"] == "FAIL"
    assert "cross-tenant package read was not denied" in result["error"]
