import json
import logging
import uuid
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("seedream")
class SeedreamProvider(BaseProvider):
    """ByteDance Seedream image generation adapter via Volcengine Ark API.

    Docs: https://www.volcengine.com/docs/82379/1541523
    API: POST https://ark.cn-beijing.volces.com/api/v3/images/generations
    Auth: Bearer token (OpenAI-compatible)
    Models:
      - doubao-seedream-5-0-260128  (Seedream 5.0 Lite, T2I + I2I, 2K/3K)
      - doubao-seedream-4-5-251128  (Seedream 4.5, T2I + I2I, up to 4K)
      - doubao-seedream-4-0-250828  (Seedream 4.0, T2I + I2I)
    Pattern: Synchronous POST (wrapped as immediate-completion task)
    """

    provider_name = "seedream"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://ark.cn-beijing.volces.com/api/v3"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        internal_id = str(uuid.uuid4())
        url = f"{self.base_url}/images/generations"

        body: Dict[str, Any] = {
            "model": request.get("model", "doubao-seedream-5-0-260128"),
            "prompt": request.get("prompt", ""),
            "size": request.get("size", request.get("resolution", "2K")),
        }

        # Image-to-image: reference image URL
        if request.get("image_url"):
            body["image"] = request["image_url"]

        # Output format (5.0 Lite supports png/jpeg)
        if request.get("output_format"):
            body["output_format"] = request["output_format"]

        # Watermark
        if request.get("watermark") is not None:
            body["watermark"] = request["watermark"]

        # Multi-image generation
        if request.get("n") is not None:
            body["n"] = request["n"]

        # Web search (5.0 Lite feature)
        if request.get("web_search"):
            body["tools"] = [{"type": "web_search"}]

        # Streaming (5.0 Lite)
        if request.get("stream"):
            body["stream"] = True

        # Sequential image generation (group/themed image sets)
        if request.get("sequential"):
            body["sequential_image_generation"] = "auto"

        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Seedream API error: {data.get('error', {}).get('message', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        # Extract image URLs from response
        image_data = data.get("data", [])
        urls = []
        for item in image_data if isinstance(image_data, list) else [image_data]:
            if isinstance(item, dict) and item.get("url"):
                urls.append(item["url"])

        result_data = {
            "_immediate_result": True,
            "_internal_id": internal_id,
            "data": urls,
            "raw_response": data,
        }
        return internal_id, result_data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        # Synchronous API - always completed
        return TaskStatus.COMPLETED, {}

    async def cancel_task(self, provider_task_id: str) -> bool:
        return False

    def _get_status_mapping(self) -> dict:
        return {
            "pending": TaskStatus.PENDING,
            "processing": TaskStatus.RUNNING,
            "completed": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
        }
