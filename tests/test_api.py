"""Tests for REST API endpoints."""

import json
import pytest
from httpx import AsyncClient

from app.config import settings
from app.models.enums import TaskStatus


@pytest.mark.asyncio
async def test_health_endpoint(client: AsyncClient):
    """Test health check returns OK."""
    response = await client.get("/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["service"] == "video-gateway"


@pytest.mark.asyncio
async def test_auth_required(client: AsyncClient):
    """Test endpoints require API key when configured."""
    # Set an API key for testing
    old_key = settings.gateway.api_key
    settings.gateway.api_key = "test-secret-key"

    try:
        response = await client.post(
            "/v1/generate",
            json={"model": "test", "prompt": "test"}
        )
        assert response.status_code == 401
        assert "api_key" not in response.json().get("code", "")  # wrong key format
    finally:
        settings.gateway.api_key = old_key


@pytest.mark.asyncio
async def test_list_models(client: AsyncClient):
    """Test listing available models."""
    response = await client.get("/v1/models")
    assert response.status_code == 200
    data = response.json()
    assert "models" in data
    assert "total_accounts" in data
    assert "healthy_accounts" in data


@pytest.mark.asyncio
async def test_get_nonexistent_task(client: AsyncClient):
    """Test getting a non-existent task returns 404."""
    response = await client.get("/v1/tasks/nonexistent-id")
    assert response.status_code == 404
    assert "not found" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_cancel_nonexistent_task(client: AsyncClient):
    """Test cancelling a non-existent task returns 404."""
    response = await client.delete("/v1/tasks/nonexistent-id")
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_list_tasks_empty(client: AsyncClient):
    """Test listing tasks when none exist."""
    response = await client.get("/v1/tasks")
    assert response.status_code == 200
    data = response.json()
    assert data["tasks"] == []
    assert data["total"] == 0


@pytest.mark.asyncio
async def test_account_health_endpoint(client: AsyncClient):
    """Test account health endpoint."""
    response = await client.get("/v1/accounts/health")
    assert response.status_code == 200
    data = response.json()
    assert "accounts" in data


@pytest.mark.asyncio
async def test_metrics_endpoint(client: AsyncClient):
    """Test Prometheus metrics endpoint."""
    response = await client.get("/metrics")
    assert response.status_code == 200
    text = response.text
    assert "video_gateway_account_health" in text
    assert "video_gateway_circuit_breaker" in text


@pytest.mark.asyncio
async def test_generate_missing_prompt(client: AsyncClient):
    """Test generate endpoint validation."""
    response = await client.post(
        "/v1/generate",
        json={"model": "test"}  # Missing prompt
    )
    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_generate_missing_model(client: AsyncClient):
    """Test generate endpoint validation for missing model."""
    response = await client.post(
        "/v1/generate",
        json={"prompt": "test"}  # Missing model
    )
    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_generate_invalid_parameters(client: AsyncClient):
    """Test generate endpoint with invalid parameters."""
    response = await client.post(
        "/v1/generate",
        json={
            "model": "test",
            "prompt": "test",
            "duration": 999,  # Exceeds max
            "task_type": "invalid_type",
        }
    )
    # Should get either 422 (validation) or a reasonable error
    assert response.status_code in (422, 503)


@pytest.mark.asyncio
async def test_task_list_pagination(client: AsyncClient):
    """Test task listing with pagination parameters."""
    response = await client.get("/v1/tasks?limit=5&offset=0")
    assert response.status_code == 200
    data = response.json()
    assert data["limit"] == 5
    assert data["offset"] == 0


@pytest.mark.asyncio
async def test_task_list_filter_by_status(client: AsyncClient):
    """Test task listing filtered by status."""
    response = await client.get("/v1/tasks?status=running")
    assert response.status_code == 200
    data = response.json()
    assert all(t["status"] == "running" for t in data["tasks"]) or data["tasks"] == []


@pytest.mark.asyncio
async def test_generate_with_invalid_model(client: AsyncClient):
    """Test that requesting an unknown model falls back to default model."""
    response = await client.post(
        "/v1/generate",
        json={
            "model": "completely-nonexistent-model-v99",
            "prompt": "test prompt",
        }
    )
    # Scheduler falls back to default model for unknown names
    # It should return a task response (possibly failed on real API)
    assert response.status_code in (200, 503)
    if response.status_code == 200:
        data = response.json()
        assert "id" in data
        assert data["status"] in ("pending", "running", "failed")
