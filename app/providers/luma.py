import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("luma")
class LumaProvider(BaseProvider):
    """Luma Dream Machine (Ray2) video generation adapter.

    Docs: https://lumalabs.ai/api
    Pattern: POST /v1/generations -> GET /v1/generations/{id} poll
    """

    provider_name = "luma"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.lumalabs.ai/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/generations"

        body = {
            "model": request.get("model", "ray-2"),
            "prompt": request.get("prompt", ""),
            "aspect_ratio": request.get("aspect_ratio", "16:9"),
            "duration": f'{request.get("duration", 5)}s',
        }
        if request.get("image_url"):
            body["keyframes"] = {
                "frame0": {"type": "image", "url": request["image_url"]}
            }
        if request.get("webhook_url"):
            body["callback_url"] = request["webhook_url"]
        if request.get("loop"):
            body["loop"] = True
        if request.get("resolution"):
            body["resolution"] = request["resolution"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Luma API error: {data.get('error', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/generations/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"Luma query error: {data.get('error', 'unknown')}")

        raw_status = data.get("state", "")
        status = self.normalize_status(raw_status)

        details = {}
        if status == TaskStatus.COMPLETED:
            video_url = data.get("video_url") or (data.get("video", {}) or {}).get("url", "")
            details["media_urls"] = [video_url] if video_url else []
        elif status == TaskStatus.FAILED:
            details["error_message"] = data.get("failure_reason", "Unknown error")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/generations/{provider_task_id}/cancel"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=self._headers())
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "queued": TaskStatus.PENDING,
            "dreaming": TaskStatus.RUNNING,
            "processing": TaskStatus.RUNNING,
            "completed": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
        }
