import logging
import warnings
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("sora")
class SoraProvider(BaseProvider):
    """OpenAI Sora video generation adapter.

    Docs: https://developers.openai.com/api/docs/guides/video-generation
          https://developers.openai.com/api/reference/resources/videos/methods/create
    Pattern: POST /videos -> GET /videos/{id} poll
    Models: sora-2, sora-2-pro

    NOTE: Sora 2 is DEPRECATED and will shut down on September 24, 2026.
          See: https://developers.openai.com/api/docs/guides/video-generation
          The models sora-2 and sora-2-pro will be unavailable after that date.
    """

    provider_name = "sora"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.openai.com/v1"
        self._warned = False

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    def _deprecation_warning(self):
        if not self._warned:
            logger.warning(
                "OpenAI Sora 2 models (sora-2, sora-2-pro) are DEPRECATED "
                "and will shut down on September 24, 2026. "
                "Plan migration to alternative providers."
            )
            self._warned = True

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        self._deprecation_warning()

        url = f"{self.base_url}/videos"

        body: Dict[str, Any] = {
            "model": request.get("model", "sora-2"),
            "prompt": request.get("prompt", ""),
            "n": request.get("n", 1),
        }
        # Duration: "4", "8", "12", "16", or "20" (string)
        if request.get("duration"):
            body["seconds"] = str(request["duration"])
        # Size: "720x1280", "1280x720", "1024x1792", "1792x1024"
        if request.get("resolution") or request.get("aspect_ratio"):
            body["size"] = request.get("resolution", "1280x720")
        # Image reference
        if request.get("image_url"):
            body["input_reference"] = request["image_url"]
        # Webhook
        if request.get("webhook_url"):
            body["webhook_url"] = request["webhook_url"]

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

        details: Dict[str, Any] = {}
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
