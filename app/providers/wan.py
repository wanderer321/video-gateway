import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("wan")
class WANProvider(BaseProvider):
    """Alibaba WAN (万相) video generation adapter via DashScope API.

    Docs: https://help.aliyun.com/zh/model-studio/wanx-vace-api-reference
    Pattern: POST /video-synthesis with X-DashScope-Async -> GET /tasks/{id} poll
    """

    provider_name = "wan"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://dashscope.aliyuncs.com/api/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
            "X-DashScope-Async": "enable",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/services/aigc/video-generation/video-synthesis"

        body = {
            "model": request.get("model", "wanx2.1-vace-plus"),
            "input": {
                "function": "image_reference" if request.get("image_url") else "text2video",
                "prompt": request.get("prompt", ""),
            },
            "parameters": {
                "size": request.get("aspect_ratio", "16:9"),
            },
        }
        if request.get("image_url"):
            body["input"]["ref_images_url"] = [request["image_url"]]
        if request.get("duration"):
            body["parameters"]["duration"] = request["duration"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"WAN API error: {data.get('message', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("output", {}).get("task_id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/tasks/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {self.account.api_key}"})
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"WAN query error: {data.get('message', 'unknown')}")

        output = data.get("output", {})
        raw_status = output.get("task_status", "")
        status = self.normalize_status(raw_status)

        details = {}
        if status == TaskStatus.COMPLETED:
            video_url = output.get("video_url", "")
            details["media_urls"] = [video_url] if video_url else []
        elif status == TaskStatus.FAILED:
            details["error_message"] = output.get("message", "Unknown error")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/tasks/{provider_task_id}/cancel"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers={"Authorization": f"Bearer {self.account.api_key}"})
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "pending": TaskStatus.PENDING,
            "running": TaskStatus.RUNNING,
            "succeeded": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
            "canceled": TaskStatus.CANCELLED,
        }
