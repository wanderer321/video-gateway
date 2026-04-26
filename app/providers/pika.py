import logging
import uuid
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("pika")
class PikaProvider(BaseProvider):
    """Pika Labs video generation adapter.

    Docs: https://pika.art/api
    Pattern: POST /generate (sync) or with callback_url for async
    """

    provider_name = "pika"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.pika.art/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/generate"

        body = {
            "model": request.get("model", "pika-2.0"),
            "prompt": request.get("prompt", ""),
            "aspect_ratio": request.get("aspect_ratio", "16:9"),
        }
        if request.get("image_url"):
            body["image_urls"] = [request["image_url"]]
        if request.get("negative_prompt"):
            body["negative_prompt"] = request["negative_prompt"]
        if request.get("webhook_url"):
            body["callback_url"] = request["webhook_url"]

        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Pika API error: {data.get('error', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        # Pika may return results directly in sync mode
        task_id = data.get("task_id", "")
        if not task_id:
            # Synchronous response - task is already done
            task_id = data.get("id", str(uuid.uuid4()))
            # Store results in data for immediate processing
            data["_immediate_result"] = True

        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        # Pika primarily uses callback/webhook; polling is limited
        url = f"{self.base_url}/tasks/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            if resp.status_code == 404:
                return TaskStatus.FAILED, {"error_message": "Task not found"}
            raise ProviderError(f"Pika query error: {resp.text}")

        raw_status = data.get("state", data.get("status", ""))
        status = self.normalize_status(raw_status)

        details = {}
        if status == TaskStatus.COMPLETED:
            video_data = data.get("data", [])
            if isinstance(video_data, list):
                details["media_urls"] = [v.get("video_url", "") for v in video_data if v.get("video_url")]
            elif isinstance(video_data, dict):
                details["media_urls"] = [video_data.get("video_url", "")]

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        logger.warning(f"Pika cancellation not supported: {provider_task_id}")
        return False

    def _get_status_mapping(self) -> dict:
        return {
            "pending": TaskStatus.PENDING,
            "processing": TaskStatus.RUNNING,
            "in_progress": TaskStatus.RUNNING,
            "completed": TaskStatus.COMPLETED,
            "succeeded": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
            "cancelled": TaskStatus.CANCELLED,
        }
