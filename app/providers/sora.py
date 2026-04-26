import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("sora")
class SoraProvider(BaseProvider):
    """OpenAI Sora video generation adapter.

    Docs: https://platform.openai.com/docs/guides/video
    Pattern: POST /v1/videos/generations -> GET /v1/videos/{id} poll
    """

    provider_name = "sora"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.openai.com/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/videos/generations"

        body = {
            "model": request.get("model", "sora-2"),
            "prompt": request.get("prompt", ""),
            "n": request.get("n", 1),
            "size": request.get("resolution", "1920x1080"),
        }
        if request.get("image_url"):
            body["image"] = request["image_url"]
        if request.get("duration"):
            body["duration"] = request["duration"]
        if request.get("aspect_ratio"):
            body["aspect_ratio"] = request["aspect_ratio"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Sora API error: {data.get('error', {}).get('message', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/videos/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"Sora query error: {data.get('error', {}).get('message', 'unknown')}")

        raw_status = data.get("status", "")
        status = self.normalize_status(raw_status)

        details = {}
        if status == TaskStatus.COMPLETED:
            video_data = data.get("data", {})
            urls = []
            for v in video_data.get("videos", []):
                if v.get("url"):
                    urls.append(v["url"])
            details["media_urls"] = urls
        elif status == TaskStatus.FAILED:
            details["error_message"] = data.get("error", {}).get("message", "Generation failed")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/videos/{provider_task_id}/cancel"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=self._headers())
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "queued": TaskStatus.PENDING,
            "pending": TaskStatus.PENDING,
            "processing": TaskStatus.RUNNING,
            "running": TaskStatus.RUNNING,
            "completed": TaskStatus.COMPLETED,
            "succeeded": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
            "cancelled": TaskStatus.CANCELLED,
        }
