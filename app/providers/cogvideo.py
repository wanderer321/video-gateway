import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("cogvideo")
class CogVideoProvider(BaseProvider):
    """ZhipuAI CogVideoX video generation adapter.

    Docs: https://open.bigmodel.cn/dev/api#video
    Pattern: POST /videos/generations -> GET /async-result/{id} poll
    """

    provider_name = "cogvideo"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://open.bigmodel.cn/api/paas/v4"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/videos/generations"

        body = {
            "model": request.get("model", "cogvideox-3"),
            "prompt": request.get("prompt", ""),
            "quality": "quality",
            "size": request.get("resolution", "1920x1080"),
        }
        if request.get("image_url"):
            body["image_url"] = request["image_url"]
        if request.get("duration") in (5, 10):
            body["duration"] = request["duration"]
        if request.get("with_audio"):
            body["with_audio"] = True
        if request.get("fps"):
            body["fps"] = request["fps"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"CogVideo API error: {data.get('error', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/async-result/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"CogVideo query error: {resp.text}")

        raw_status = data.get("task_status", "")
        status = self.normalize_status(raw_status)

        details = {}
        if status == TaskStatus.COMPLETED:
            video_result = data.get("video_result", [])
            details["media_urls"] = video_result if isinstance(video_result, list) else [video_result]
        elif status == TaskStatus.FAILED:
            details["error_message"] = data.get("error", "Generation failed")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        logger.warning(f"CogVideo does not support task cancellation: {provider_task_id}")
        return False

    def _get_status_mapping(self) -> dict:
        return {
            "processing": TaskStatus.RUNNING,
            "running": TaskStatus.RUNNING,
            "success": TaskStatus.COMPLETED,
            "succeed": TaskStatus.COMPLETED,
            "completed": TaskStatus.COMPLETED,
            "fail": TaskStatus.FAILED,
            "failed": TaskStatus.FAILED,
        }
