"""Comprehensive security, authentication, RBAC, rate-limit, and secret tests."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
import jwt
import pytest

from app.core.config import Settings
from app.core.security import hash_password, verify_password
from app.main import create_app
from tests.conftest import TEST_JWT_SECRET


def _register_and_login(
    client: TestClient, email: str, password: str = "StrongPass123!"
) -> dict[str, object]:
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": email.split("@")[0], "password": password},
    )
    assert reg.status_code == 201
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    return login.json()  # type: ignore[return-value]


def test_unauthenticated_requests_are_rejected(anon_client: TestClient) -> None:
    protected_gets = [
        "/api/v1",
        "/api/v1/projects",
        "/api/v1/telemetry/overview",
        "/api/v1/alerts/rules",
        "/api/v1/incidents",
        "/api/v1/slos",
        "/api/v1/users",
    ]
    for path in protected_gets:
        resp = anon_client.get(path)
        assert resp.status_code == 401, f"Expected 401 for {path}, got {resp.status_code}"


def test_invalid_and_expired_tokens_rejected(anon_client: TestClient) -> None:
    session = _register_and_login(anon_client, "admin@nexus.local")
    user_id = session["user"]["id"]  # type: ignore[index]

    bad = anon_client.get("/api/v1/projects", headers={"Authorization": "Bearer invalid.jwt.token"})
    assert bad.status_code == 401

    expired_payload = {
        "sub": user_id,
        "email": "admin@nexus.local",
        "role": "admin",
        "type": "access",
        "exp": int((datetime.now(timezone.utc) - timedelta(minutes=5)).timestamp()),
    }
    expired_token = jwt.encode(expired_payload, TEST_JWT_SECRET, algorithm="HS256")
    exp_resp = anon_client.get(
        "/api/v1/projects", headers={"Authorization": f"Bearer {expired_token}"}
    )
    assert exp_resp.status_code == 401


def test_password_hashing_and_brute_force_lockout(anon_client: TestClient) -> None:
    hashed = hash_password("MySecretPass99!")
    assert "MySecretPass99!" not in hashed
    assert verify_password("MySecretPass99!", hashed) is True
    assert verify_password("WrongPass!", hashed) is False

    _register_and_login(anon_client, "user@nexus.local", "CorrectPass123!")

    for _ in range(5):
        fail = anon_client.post(
            "/api/v1/auth/login",
            json={"email": "user@nexus.local", "password": "WrongPassword!"},
        )
        assert fail.status_code == 401

    locked = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "user@nexus.local", "password": "CorrectPass123!"},
    )
    assert locked.status_code == 429


def test_refresh_token_rotation_revocation_and_reuse_detection(
    anon_client: TestClient,
) -> None:
    session = _register_and_login(anon_client, "admin@nexus.local")
    refresh_1 = str(session["refresh_token"])

    # Rotate once
    rot = anon_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert rot.status_code == 200
    refresh_2 = rot.json()["refresh_token"]
    assert refresh_2 != refresh_1

    # Reusing revoked refresh_1 fails AND revokes active refresh_2
    reuse = anon_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_1})
    assert reuse.status_code == 401

    after_reuse = anon_client.post("/api/v1/auth/refresh", json={"refresh_token": refresh_2})
    assert after_reuse.status_code == 401

    # Logout revokes a fresh token
    session_2 = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "admin@nexus.local", "password": "StrongPass123!"},
    ).json()
    logout_resp = anon_client.post(
        "/api/v1/auth/logout", json={"refresh_token": session_2["refresh_token"]}
    )
    assert logout_resp.status_code == 204
    revoked_use = anon_client.post(
        "/api/v1/auth/refresh", json={"refresh_token": session_2["refresh_token"]}
    )
    assert revoked_use.status_code == 401


def test_rbac_permissions_privilege_escalation_and_actor_spoofing(
    anon_client: TestClient,
) -> None:
    # First user bootstraps as admin
    admin = _register_and_login(anon_client, "admin@nexus.local")
    assert admin["user"]["role"] == "admin"  # type: ignore[index]
    admin_hdr = {"Authorization": f"Bearer {admin['access_token']}"}

    # Second public signup is always viewer (even if client sends extra fields)
    viewer_reg = anon_client.post(
        "/api/v1/auth/register",
        json={
            "email": "viewer@nexus.local",
            "full_name": "Viewer",
            "password": "StrongPass123!",
            "role": "admin",
        },
    )
    assert viewer_reg.status_code == 201
    assert viewer_reg.json()["role"] == "viewer"

    viewer_login = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@nexus.local", "password": "StrongPass123!"},
    ).json()
    viewer_hdr = {"Authorization": f"Bearer {viewer_login['access_token']}"}
    viewer_id = viewer_login["user"]["id"]

    # Viewer can read, cannot mutate
    assert anon_client.get("/api/v1/projects", headers=viewer_hdr).status_code == 200
    assert (
        anon_client.post(
            "/api/v1/projects", json={"name": "forbidden-svc"}, headers=viewer_hdr
        ).status_code
        == 403
    )
    assert (
        anon_client.post(
            "/api/v1/alerts/rules",
            json={
                "name": "r",
                "service_name": "s",
                "metric_type": "error_rate",
                "threshold": 0.1,
            },
            headers=viewer_hdr,
        ).status_code
        == 403
    )
    assert (
        anon_client.post("/api/v1/alerts/evaluate", headers=viewer_hdr).status_code == 403
    )
    assert (
        anon_client.post(
            "/api/v1/incidents",
            json={"title": "t", "service_name": "s"},
            headers=viewer_hdr,
        ).status_code
        == 403
    )
    assert anon_client.get("/api/v1/users", headers=viewer_hdr).status_code == 403

    # Admin promotes viewer -> operator
    promo = anon_client.patch(
        f"/api/v1/users/{viewer_id}/role",
        json={"role": "operator"},
        headers=admin_hdr,
    )
    assert promo.status_code == 200
    assert promo.json()["role"] == "operator"

    op_login = anon_client.post(
        "/api/v1/auth/login",
        json={"email": "viewer@nexus.local", "password": "StrongPass123!"},
    ).json()
    op_hdr = {"Authorization": f"Bearer {op_login['access_token']}"}

    # Operator can create/transition incidents, but cannot manage alert rules or users
    inc = anon_client.post(
        "/api/v1/incidents",
        json={"title": "Real Incident", "service_name": "order-service"},
        headers=op_hdr,
    )
    assert inc.status_code == 201
    inc_id = inc.json()["id"]

    # Spoofed actor in payload must be ignored; authenticated email is recorded
    ack = anon_client.patch(
        f"/api/v1/incidents/{inc_id}",
        json={"status": "investigating", "actor": "spoofed-superadmin"},
        headers=op_hdr,
    )
    assert ack.status_code == 200

    note = anon_client.post(
        f"/api/v1/incidents/{inc_id}/notes",
        json={"actor": "spoofed-superadmin", "message": "Investigating root cause."},
        headers=op_hdr,
    )
    assert note.status_code == 201
    assert note.json()["actor"] == "viewer@nexus.local"

    detail = anon_client.get(f"/api/v1/incidents/{inc_id}", headers=op_hdr).json()
    actors = {e["actor"] for e in detail["timeline"]}
    assert "spoofed-superadmin" not in actors
    assert "viewer@nexus.local" in actors

    assert anon_client.get("/api/v1/users", headers=op_hdr).status_code == 403


def test_rate_limiting_security_headers_and_cors(migrated_sqlite_url: str) -> None:
    settings = Settings(
        NEXUS_ENV="test",
        NEXUS_LOG_LEVEL="WARNING",
        DATABASE_URL=migrated_sqlite_url,
        NEXUS_JWT_SECRET=TEST_JWT_SECRET,
        RATE_LIMIT_ENABLED=True,
        CORS_ORIGINS="http://localhost:3001",
    )
    app = create_app(settings=settings)
    with TestClient(app) as rl_client:
        # Security headers present on responses
        health = rl_client.get("/health", headers={"Origin": "http://evil.example.com"})
        assert health.status_code == 200
        assert health.headers["X-Content-Type-Options"] == "nosniff"
        assert health.headers["X-Frame-Options"] == "DENY"
        assert "access-control-allow-origin" not in health.headers

        # Allowed CORS origin works
        ok_cors = rl_client.get("/health", headers={"Origin": "http://localhost:3001"})
        assert ok_cors.headers["access-control-allow-origin"] == "http://localhost:3001"

        # Exceed auth_register rate limit (20/min)
        for i in range(20):
            rl_client.post(
                "/api/v1/auth/register",
                json={
                    "email": f"u{i}@nexus.local",
                    "full_name": "U",
                    "password": "StrongPass123!",
                },
            )
        blocked = rl_client.post(
            "/api/v1/auth/register",
            json={
                "email": "u99@nexus.local",
                "full_name": "U",
                "password": "StrongPass123!",
            },
        )
        assert blocked.status_code == 429
        assert "Retry-After" in blocked.headers


def test_production_requires_strong_jwt_secret() -> None:
    bad_settings = Settings(NEXUS_ENV="production", NEXUS_JWT_SECRET=None)
    with pytest.raises(RuntimeError, match="NEXUS_JWT_SECRET"):
        create_app(settings=bad_settings)

    placeholder_settings = Settings(
        NEXUS_ENV="production",
        NEXUS_JWT_SECRET="replace-with-32-plus-char-random-secret",
    )
    with pytest.raises(RuntimeError, match="NEXUS_JWT_SECRET"):
        create_app(settings=placeholder_settings)

