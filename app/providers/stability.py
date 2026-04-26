import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("stability")
class StabilityProvider(BaseProvider):
    """Stability AI image generation adapter.

    Docs: https://platform.stability.ai/docs/api-reference
    Pattern: POST /generation/{engine}/text-to-image (synchronous)
    Note: Stability AI's standard API is synchronous; we treat it as a task.
    """

    provider_name = "stability"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.stability.ai/v2beta"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
            "Accept": "application/json",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        # Stability API is synchronous - we create a task ID internally
        import uuid
        internal_id = str(uuid.uuid4())

        url = f"{self.base_url}/stable-image/generate/sd3"

        body = {
            "model": request.get("model", "sd3.5-large"),
            "prompt": request.get("prompt", ""),
            "aspect_ratio": request.get("aspect_ratio", "16:9"),
            "output_format": "png",
        }
        if request.get("negative_prompt"):
            body["negative_prompt"] = request["negative_prompt"]
        if request.get("seed"):
            body["seed"] = request["seed"]

        # SD3 is synchronous
        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Stability AI error: {data.get('message', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        # Store the actual result data for immediate processing
        result_data = {
            "_immediate_result": True,
            "_internal_id": internal_id,
            "data": data,
        }
        return internal_id, result_data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        # SD3 is synchronous, so if we're checking, it's either done or the task
        # submitted via an async queue (custom deployment)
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
