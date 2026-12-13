from __future__ import annotations

from fastapi.testclient import TestClient


def test_execution_endpoints_exist(monkeypatch) -> None:
    monkeypatch.setenv("API_USER", "admin")
    monkeypatch.setenv("API_ROLE", "administrator")

    monkeypatch.setenv("APP_ENV", "development")
    monkeypatch.setenv("API_ENABLE_MOCK_ROUTES", "1")
    from webapi.app import create_app

    client = TestClient(create_app(read_only=False))
    login = client.post("/api/v1/auth/login", json={"username": "admin", "password": "Synthetic-only-password-2026!"})
    assert login.status_code == 200
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    for path in [
        "/api/v1/mock/execution",
        "/api/v1/mock/execution/status",
        "/api/v1/mock/execution/jobs",
        "/api/v1/mock/execution/progress",
        "/api/v1/mock/execution/performance",
        "/api/v1/mock/execution/heartbeat",
        "/api/v1/mock/execution/watchdog",
        "/api/v1/mock/execution/report",
        "/api/v1/mock/execution/incidents",
        "/api/v1/mock/execution-metrics",
    ]:
        response = client.get(path, headers=headers)
        assert response.status_code == 200

    execution_id = client.get("/api/v1/mock/execution/status", headers=headers).json().get("execution_id")
    if execution_id:
        for path in [
            f"/api/v1/mock/execution/{execution_id}",
            f"/api/v1/mock/execution/{execution_id}/timeline",
            f"/api/v1/mock/execution/{execution_id}/jobs",
            f"/api/v1/mock/execution/{execution_id}/metrics",
            f"/api/v1/mock/execution/{execution_id}/artifacts",
        ]:
            response = client.get(path, headers=headers)
            assert response.status_code == 200

    for path in [
        "/api/v1/mock/execution/pause",
        "/api/v1/mock/execution/resume",
        "/api/v1/mock/execution/cancel",
        "/api/v1/mock/execution/retry",
    ]:
        response = client.post(path, headers=headers)
        assert response.status_code == 200
