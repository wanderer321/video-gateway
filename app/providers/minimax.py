import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("minimax")
class MiniMaxProvider(BaseProvider):
    """MiniMax Hailuo video generation adapter.

    Docs: https://platform.minimaxi.com/document/
    Pattern: POST /v1/video/generate -> GET /v1/video/status/{id} poll
    """

    provider_name = "minimax"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.minimax.chat/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/video/generations"

        body = {
            "model": request.get("model", "hailuo-2.3"),
            "prompt": request.get("prompt", ""),
            "aspect_ratio": request.get("aspect_ratio", "16:9"),
        }
        if request.get("image_url"):
            body["image_url"] = request["image_url"]
        if request.get("duration"):
            body["duration"] = request["duration"]
        if request.get("webhook_url"):
            body["callback_url"] = request["webhook_url"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400 or data.get("base_resp", {}).get("status_code", 0) != 0:
            msg = data.get("base_resp", {}).get("status_msg", "unknown")
            raise ProviderError(
                f"MiniMax API error: {msg}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("task_id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/video/status/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"MiniMax query error: {resp.text}")

        raw_status = data.get("status", "")
        status = self.normalize_status(raw_status)

        details = {"progress": data.get("progress", 0)}
        if status == TaskStatus.COMPLETED:
            videos = data.get("videos", [])
            details["media_urls"] = [v.get("url") for v in videos if v.get("url")]
        elif status == TaskStatus.FAILED:
            details["error_message"] = data.get("error_message", "Generation failed")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/video/cancel/{provider_task_id}"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=self._headers())
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "created": TaskStatus.PENDING,
            "queued": TaskStatus.PENDING,
            "in_progress": TaskStatus.RUNNING,
            "processing": TaskStatus.RUNNING,
            "completed": TaskStatus.COMPLETED,
            "succeed": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
        }
