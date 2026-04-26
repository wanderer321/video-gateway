"""End-to-end integration tests with mocked provider HTTP APIs."""

import json

import pytest
import respx
from httpx import AsyncClient, Response

from app.models.enums import TaskStatus


@pytest.mark.asyncio
async def test_full_task_lifecycle(client: AsyncClient):
    """Test the complete task lifecycle: submit -> poll -> complete."""
    from app.database import async_session_factory
    from app.models.task import TaskModel
    from sqlalchemy import select

    submit_url = "https://api-beijing.klingai.com/v1/videos/text2video"
    task_id_url = None

    async def submit_handler(request):
        nonlocal task_id_url
        body = json.loads(request.content)
        provider_task_id = "mock-kling-task-12345"
        task_id_url = f"https://api-beijing.klingai.com/v1/videos/text2video/{provider_task_id}"
        return Response(
            200,
            json={
                "code": 0,
                "message": "success",
                "data": {"task_id": provider_task_id},
            },
        )

    async def check_handler(request):
        return Response(
            200,
            json={
                "code": 0,
                "message": "success",
                "data": {
                    "task_id": "mock-kling-task-12345",
                    "task_status": "succeed",
                    "task_status_msg": "success",
                    "task_result": {
                        "videos": [
                            {"url": "https://example.com/video1.mp4", "duration": 5},
                            {"url": "https://example.com/video2.mp4", "duration": 5},
                        ]
                    },
                },
            },
        )

    async def check_running_handler(request):
        return Response(
            200,
            json={
                "code": 0,
                "message": "success",
                "data": {
                    "task_id": "mock-kling-task-12345",
                    "task_status": "processing",
                    "task_status_msg": "processing",
                },
            },
        )

    with respx.mock:
        submit_route = respx.post(submit_url).mock(side_effect=submit_handler)

        response = await client.post(
            "/v1/generate",
            json={
                "model": "kling/kling-v2.6",
                "prompt": "A cat walking on the moon",
                "task_type": "text-to-video",
                "aspect_ratio": "16:9",
                "duration": 5,
            },
        )

        assert response.status_code == 200
        data = response.json()
        task_id = data["id"]
        assert data["status"] == "running"
        assert data["task"]["status"] == "running"
        assert data["task"]["provider"] == "kling"

        # Verify task stored in database
        async with async_session_factory() as session:
            result = await session.execute(
                select(TaskModel).where(TaskModel.id == task_id)
            )
            db_task = result.scalar_one_or_none()
            assert db_task is not None
            assert db_task.status == TaskStatus.RUNNING.value
            assert db_task.provider == "kling"
            assert db_task.original_task_id == "mock-kling-task-12345"

        # Now simulate poller checking the task - first return running
        check_route = respx.get(task_id_url).mock(side_effect=check_running_handler)

        from app.providers.factory import create_provider_for_account
        provider = create_provider_for_account("kling", None)
        status, details = await provider.check_task("mock-kling-task-12345")
        assert status == TaskStatus.RUNNING

        # Then return completed
        check_route.side_effect = check_handler
        status, details = await provider.check_task("mock-kling-task-12345")
        assert status == TaskStatus.COMPLETED
        assert len(details["media_urls"]) == 2
        assert details["media_urls"][0] == "https://example.com/video1.mp4"

        # Verify task can be retrieved via API
        get_resp = await client.get(f"/v1/tasks/{task_id}")
        assert get_resp.status_code == 200
        task_data = get_resp.json()
        assert task_data["id"] == task_id


@pytest.mark.asyncio
async def test_provider_failover(client: AsyncClient):
    """Test that failover works when primary provider fails with retryable error."""
    with respx.mock:
        # Mock Kling submit to return 500 (retryable)
        respx.post("https://api-beijing.klingai.com/v1/videos/text2video").mock(
            return_value=Response(500, json={"error": "internal error"})
        )

        response = await client.post(
            "/v1/generate",
            json={
                "model": "kling/kling-v2.6",
                "prompt": "test failover",
                "task_type": "text-to-video",
            },
        )

        # Should handle gracefully - either failover or fail with error
        assert response.status_code in (200, 503)
        if response.status_code == 200:
            data = response.json()
            assert data["status"] in ("pending", "running", "failed")


@pytest.mark.asyncio
async def test_task_list_with_data(client: AsyncClient):
    """Test task listing when tasks exist in database."""
    from app.database import async_session_factory
    from app.models.task import TaskModel
    from app.models.enums import TaskStatus
    from datetime import datetime, timezone
    import uuid

    task_id = str(uuid.uuid4())
    async with async_session_factory() as session:
        task = TaskModel(
            id=task_id,
            provider="kling",
            account_id="test-account",
            model="kling/kling-v2.6",
            request_type="text-to-video",
            status=TaskStatus.COMPLETED.value,
            progress=100,
            original_task_id="test-original-id",
        )
        task.request = {"prompt": "test", "model": "kling-v2.6"}
        session.add(task)
        await session.commit()

    # List all tasks
    response = await client.get("/v1/tasks")
    assert response.status_code == 200
    data = response.json()
    assert len(data["tasks"]) >= 1

    # Filter by status
    response = await client.get("/v1/tasks?status=completed")
    assert response.status_code == 200
    data = response.json()
    assert any(t["id"] == task_id for t in data["tasks"])

    # Filter by provider
    response = await client.get("/v1/tasks?provider=kling")
    assert response.status_code == 200

    # Verify task detail
    response = await client.get(f"/v1/tasks/{task_id}")
    assert response.status_code == 200
    detail = response.json()
    assert detail["status"] == "completed"
    assert detail["provider"] == "kling"


@pytest.mark.asyncio
async def test_concurrent_task_submission(client: AsyncClient):
    """Test that multiple concurrent task submissions work correctly."""
    # Reset scheduler state to avoid test pollution
    from app.scheduler.engine import scheduler
    scheduler._initialized = False

    import asyncio

    prompts = ["cat video", "dog video", "bird video", "fish video", "sunset"]
    api_tasks = []
    for prompt in prompts:
        api_tasks.append(
            client.post(
                "/v1/generate",
                json={
                    "model": "kling/kling-v2.6",
                    "prompt": prompt,
                    "task_type": "text-to-video",
                },
            )
        )

    responses = await asyncio.gather(*api_tasks)
    # All should return 200 (some tasks may fail at provider level but API should accept them)
    for r in responses:
        assert r.status_code == 200, f"Non-200 response: {r.status_code} {r.text[:200]}"

    task_ids = set()
    for r in responses:
        data = r.json()
        task_ids.add(data["id"])
        # Tasks should be in running or failed state (provider API not available)
        assert data["status"] in ("running", "failed"), f"Unexpected status: {data['status']}"

    # All tasks should have unique IDs
    assert len(task_ids) == len(prompts)
