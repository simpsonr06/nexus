"""Tests for /api/v1/projects endpoints."""

from __future__ import annotations

import uuid

from fastapi.testclient import TestClient


def test_create_and_get_project(client: TestClient) -> None:
    org_id = str(uuid.uuid4())
    create_resp = client.post(
        "/api/v1/projects",
        json={
            "name": "  billing-api  ",
            "description": "Core billing service",
            "environment": "production",
            "organisation_id": org_id,
        },
    )
    assert create_resp.status_code == 201
    created = create_resp.json()

    assert uuid.UUID(created["id"])
    assert created["organisation_id"] == org_id
    assert created["name"] == "billing-api"
    assert created["description"] == "Core billing service"
    assert created["environment"] == "production"
    assert "created_at" in created
    assert "updated_at" in created

    get_resp = client.get(f"/api/v1/projects/{created['id']}")
    assert get_resp.status_code == 200
    assert get_resp.json() == created


def test_list_projects(client: TestClient) -> None:
    client.post("/api/v1/projects", json={"name": "svc-alpha", "environment": "staging"})
    client.post("/api/v1/projects", json={"name": "svc-beta", "environment": "development"})

    list_resp = client.get("/api/v1/projects")
    assert list_resp.status_code == 200
    body = list_resp.json()
    assert body["total"] == 2
    assert len(body["items"]) == 2
    assert {item["name"] for item in body["items"]} == {"svc-alpha", "svc-beta"}


def test_project_validation_rejects_invalid_payloads(client: TestClient) -> None:
    blank_name = client.post("/api/v1/projects", json={"name": "   "})
    assert blank_name.status_code == 422
    assert blank_name.json()["error"]["code"] == "validation_error"

    bad_env = client.post(
        "/api/v1/projects",
        json={"name": "valid-svc", "environment": "invalid-env"},
    )
    assert bad_env.status_code == 422
    assert bad_env.json()["error"]["code"] == "validation_error"


def test_get_unknown_project_returns_404_and_invalid_uuid_returns_422(
    client: TestClient,
) -> None:
    missing_id = str(uuid.uuid4())
    not_found = client.get(f"/api/v1/projects/{missing_id}")
    assert not_found.status_code == 404
    assert not_found.json()["error"]["code"] == "not_found"

    bad_uuid = client.get("/api/v1/projects/not-a-uuid")
    assert bad_uuid.status_code == 422
    assert bad_uuid.json()["error"]["code"] == "validation_error"

