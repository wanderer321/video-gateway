import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("minimax")
class MiniMaxProvider(BaseProvider):
    """MiniMax Hailuo video generation adapter.

    Docs: https://platform.minimaxi.com/docs/release-notes/apis
    Models: MiniMax-Hailuo-2.3, MiniMax-Hailuo-2.3-Fast, MiniMax-Hailuo-02
    Pattern: POST /v1/tasks/submit -> GET /v1/tasks/status poll
    Features: camera movement controls (e.g. [左移], [推进]), prompt optimizer,
              first/last frame image reference, 1080P resolution
    """

    provider_name = "minimax"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.minimaxi.com/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/tasks/submit"

        body: Dict[str, Any] = {
            "model": request.get("model", "MiniMax-Hailuo-2.3"),
            "input": {
                "prompt": request.get("prompt", ""),
            },
            "parameters": {
                "duration": request.get("duration", 6),
            },
        }

        # Image reference (first frame)
        if request.get("image_url"):
            body["input"]["first_frame_image"] = request["image_url"]

        # Optional: end frame image (Hailuo-02 supports first+last frame)
        if request.get("end_image_url"):
            body["input"]["last_frame_image"] = request["end_image_url"]

        # Resolution
        resolution = request.get("resolution")
        if resolution:
            body["parameters"]["resolution"] = resolution
        else:
            # Default to 1080P for better quality
            body["parameters"]["resolution"] = "1080P"

        # Aspect ratio
        if request.get("aspect_ratio"):
            body["parameters"]["aspect_ratio"] = request["aspect_ratio"]

        # Prompt optimizer
        if request.get("prompt_optimizer") is not None:
            body["parameters"]["prompt_optimizer"] = request["prompt_optimizer"]

        # Watermark
        if request.get("watermark") is not None:
            body["parameters"]["aigc_watermark"] = request["watermark"]

        # Webhook / callback
        webhook_url = request.get("webhook_url") or request.get("callback_url")
        if webhook_url:
            body["parameters"]["callback_url"] = webhook_url

        # Camera movement control can be embedded in prompt using brackets:
        # e.g. "A cat runs [左移]", "A dragon flies [推进]"
        # No extra parameter needed - just pass the prompt as-is

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        # MiniMax returns base_resp with status_code
        base_resp = data.get("base_resp", {})
        if resp.status_code >= 400 or base_resp.get("status_code", 0) != 0:
            msg = base_resp.get("status_msg", "unknown")
            raise ProviderError(
                f"MiniMax API error: {msg}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("task_id", "")
        if not task_id:
            raise ProviderError("MiniMax: no task_id in response")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/tasks/status"
        params = {"task_id": provider_task_id}

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, params=params, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"MiniMax query error: {resp.text[:200]}")

        base_resp = data.get("base_resp", {})
        if base_resp.get("status_code", 0) != 0:
            raise ProviderError(f"MiniMax query error: {base_resp.get('status_msg', 'unknown')}")

        output = data.get("output", {})
        raw_status = output.get("task_status", "")
        status = self.normalize_status(raw_status)

        details: Dict[str, Any] = {"progress": 0}
        if status == TaskStatus.COMPLETED:
            urls = output.get("urls", [])
            details["media_urls"] = urls if isinstance(urls, list) else [urls]
        elif status == TaskStatus.FAILED:
            details["error_message"] = output.get("error_message", "Generation failed")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        # MiniMax doesn't officially support cancellation via current API
        logger.warning(f"MiniMax task cancellation not officially supported: {provider_task_id}")
        return False

    def _get_status_mapping(self) -> dict:
        return {
            "Pending": TaskStatus.PENDING,
            "Queue": TaskStatus.PENDING,
            "Running": TaskStatus.RUNNING,
            "Processing": TaskStatus.RUNNING,
            "Success": TaskStatus.COMPLETED,
            "Succeed": TaskStatus.COMPLETED,
            "Completed": TaskStatus.COMPLETED,
            "Failed": TaskStatus.FAILED,
            "Failure": TaskStatus.FAILED,
        }
