import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("midjourney")
class MidjourneyProvider(BaseProvider):
    """Midjourney image generation adapter (via THIRD-PARTY API).

    IMPORTANT: Midjourney does NOT provide an official public REST API.
    This adapter uses a third-party Discord-bridge API pattern (e.g., useapi.net,
    PiAPI, or self-hosted mjproxy). You must set the base_url to your
    third-party API endpoint.

    Docs:
      - Official (Discord/web only): https://docs.midjourney.com/
      - Third-party API examples: https://useapi.net/docs/midjourney
    Pattern: POST /mj/submit/imagine -> GET /mj/task/{id}/fetch poll
    Auth: Bearer token (varies by third-party provider)
    """

    provider_name = "midjourney"

    def __init__(self, account):
        super().__init__(account)
        # Default is a placeholder — user must configure their third-party endpoint
        self.base_url = account.base_url or "https://api.midjourney.com/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        # Midjourney uses imagine endpoint (third-party Discord-bridge API)
        url = f"{self.base_url}/mj/submit/imagine"

        prompt = request.get("prompt", "")
        # Inject aspect ratio into prompt (Midjourney style)
        if request.get("aspect_ratio") and "--ar" not in prompt:
            prompt += f" --ar {request['aspect_ratio']}"

        body: Dict[str, Any] = {
            "prompt": prompt,
        }
        if request.get("webhook_url"):
            body["notifyHook"] = request["webhook_url"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Midjourney API error: {data.get('description', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("result", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/mj/task/{provider_task_id}/fetch"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"Midjourney query error: {resp.text}")

        raw_status = data.get("status", "")
        status = self.normalize_status(raw_status)

        details: Dict[str, Any] = {"progress": data.get("progress", 0)}
        if status == TaskStatus.COMPLETED:
            image_url = data.get("imageUrl", "")
            details["media_urls"] = [image_url] if image_url else []
            # MJ returns buttons for upscale/variation
            details["buttons"] = data.get("buttons", [])
        elif status == TaskStatus.FAILED:
            details["error_message"] = data.get("failReason", "Generation failed")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/mj/task/{provider_task_id}/cancel"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=self._headers())
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "new": TaskStatus.PENDING,
            "preparing": TaskStatus.PENDING,
            "waiting": TaskStatus.PENDING,
            "in_progress": TaskStatus.RUNNING,
            "running": TaskStatus.RUNNING,
            "success": TaskStatus.COMPLETED,
            "succeeded": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
            "cancelled": TaskStatus.CANCELLED,
        }
