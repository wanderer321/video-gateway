import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


# Map aspect ratio strings to Runway dimension ratios
_ASPECT_TO_RUNWAY = {
    "16:9": "1280:720",
    "9:16": "720:1280",
    "1:1": "1024:1024",
    "4:3": "1024:768",
    "3:4": "768:1024",
    "21:9": "2560:1080",
    "3:2": "1200:800",
    "2:3": "800:1200",
}


@ProviderRegistry.register("runway")
class RunwayProvider(BaseProvider):
    """Runway Gen video generation adapter.

    Docs: https://docs.dev.runwayml.com/
    Pattern: POST /v1/tasks -> GET /v1/tasks/{id} poll
    Models: gen4.5 (T2V + I2V), gen4_turbo (I2V), gen4_aleph (V2V)
    """

    provider_name = "runway"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.runway.team/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "X-API-Key": self.account.api_key,
            "X-Runway-Version": "2025-04-01",
        }

    def _convert_aspect_ratio(self, aspect_ratio: str) -> str:
        """Convert aspect ratio string to Runway dimension format."""
        return _ASPECT_TO_RUNWAY.get(aspect_ratio, aspect_ratio)

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/tasks"

        body: Dict[str, Any] = {
            "model": request.get("model", "gen4.5"),
            "promptText": request.get("prompt", ""),
            "ratio": self._convert_aspect_ratio(request.get("aspect_ratio", "16:9")),
        }
        if request.get("image_url"):
            body["promptImage"] = request["image_url"]
        if request.get("duration"):
            body["duration"] = request["duration"]
        if request.get("webhook_url"):
            body["webhookUrl"] = request["webhook_url"]
        if request.get("seed") is not None:
            body["seed"] = request["seed"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Runway API error: {data.get('error', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/tasks/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"Runway query error: {data.get('error', 'unknown')}")

        raw_status = data.get("status", "")
        status = self.normalize_status(raw_status)

        details: Dict[str, Any] = {}
        if status == TaskStatus.COMPLETED:
            output = data.get("output", {})
            urls = []
            for key in ("video_url", "image_url"):
                if output.get(key):
                    urls.append(output[key])
            details["media_urls"] = urls
        elif status == TaskStatus.FAILED:
            details["error_message"] = data.get("fail_reason", "Unknown error")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/tasks/{provider_task_id}"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.delete(url, headers=self._headers())
        return resp.status_code == 204

    def _get_status_mapping(self) -> dict:
        return {
            "pending": TaskStatus.PENDING,
            "queued": TaskStatus.PENDING,
            "running": TaskStatus.RUNNING,
            "processing": TaskStatus.RUNNING,
            "succeeded": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
            "cancelled": TaskStatus.CANCELLED,
        }
