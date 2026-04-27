import logging
import uuid
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("pixverse")
class PixVerseProvider(BaseProvider):
    """PixVerse video generation adapter.

    Docs: https://docs.platform.pixverse.ai/
    Pattern: POST /generate -> GET /result/{id} poll
    Models:
      - pixverse-v5 (1080p/8s, effects)
      - pixverse-v5.5 (audio, multi-clip, 10s)
      - pixverse-v5.6 (latest, improved quality)
    """

    provider_name = "pixverse"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.pixverse.ai/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/generate"

        body: Dict[str, Any] = {
            "taskUUID": str(uuid.uuid4()),
            "model": request.get("model", "pixverse-v5"),
            "prompt": request.get("prompt", ""),
            "aspect_ratio": request.get("aspect_ratio", "16:9"),
        }
        if request.get("image_url"):
            body["image_url"] = request["image_url"]
        if request.get("duration"):
            body["duration"] = request["duration"]
        if request.get("webhook_url"):
            body["webhookURL"] = request["webhook_url"]
        if request.get("negative_prompt"):
            body["negative_prompt"] = request["negative_prompt"]
        if request.get("seed") is not None:
            body["seed"] = request["seed"]
        if request.get("audio"):
            body["audio"] = True
        if request.get("effect"):
            body["effect"] = request["effect"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"PixVerse API error: {data.get('error', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("taskUUID") or data.get("id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/result/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"PixVerse query error: {resp.text}")

        raw_status_raw = data.get("status", "")
        if isinstance(raw_status_raw, dict):
            raw_status = raw_status_raw.get("status", "")
        else:
            raw_status = raw_status_raw
        status = self.normalize_status(str(raw_status))

        details: Dict[str, Any] = {}
        if status == TaskStatus.COMPLETED:
            result = data.get("result", {}) if isinstance(data.get("result"), dict) else {}
            urls = []
            output = result.get("output", []) if isinstance(result, dict) else data.get("output", [])
            for item in output if isinstance(output, list) else []:
                if isinstance(item, dict) and item.get("url"):
                    urls.append(item["url"])
            details["media_urls"] = urls
        elif status == TaskStatus.FAILED:
            details["error_message"] = data.get("error", "Generation failed")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        logger.warning(f"PixVerse cancellation not fully supported: {provider_task_id}")
        return False

    def _get_status_mapping(self) -> dict:
        return {
            "pending": TaskStatus.PENDING,
            "processing": TaskStatus.RUNNING,
            "in_progress": TaskStatus.RUNNING,
            "successful": TaskStatus.COMPLETED,
            "completed": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
            "deleted": TaskStatus.CANCELLED,
            "contents_moderation": TaskStatus.FAILED,
        }
