import logging
import uuid
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("stability")
class StabilityProvider(BaseProvider):
    """Stability AI image generation adapter.

    Docs: https://platform.stability.ai/docs/api-reference
    Pattern: POST /v2beta/stable-image/generate/sd3 (synchronous, multipart/form-data)
    Note: Stability AI's API uses multipart/form-data, not JSON.
          Response is binary image data or JSON with base64 image.
    """

    provider_name = "stability"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.stability.ai/v2beta"

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        internal_id = str(uuid.uuid4())

        url = f"{self.base_url}/stable-image/generate/sd3"

        # Stability API uses multipart/form-data
        form_data: Dict[str, Any] = {
            "prompt": request.get("prompt", ""),
            "model": request.get("model", "sd3.5-large"),
            "aspect_ratio": request.get("aspect_ratio", "16:9"),
            "output_format": request.get("output_format", "png"),
        }
        if request.get("negative_prompt"):
            form_data["negative_prompt"] = request["negative_prompt"]
        if request.get("seed") is not None:
            form_data["seed"] = str(request["seed"])
        if request.get("cfg_scale") is not None:
            form_data["cfg_scale"] = str(request["cfg_scale"])
        if request.get("style_preset"):
            form_data["style_preset"] = request["style_preset"]

        headers = {
            "authorization": f"Bearer {self.account.api_key}",
            "accept": "application/json",
        }

        async with httpx.AsyncClient(timeout=120) as client:
            resp = await client.post(
                url,
                data=form_data,
                files={"none": ""},  # forces multipart/form-data
                headers=headers,
            )

        if resp.status_code >= 400:
            try:
                error_data = resp.json()
                error_msg = error_data.get("message", str(error_data))
            except Exception:
                error_msg = resp.text[:200]
            raise ProviderError(
                f"Stability AI error: {error_msg}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        result = resp.json()
        # Response: {"image": "base64...", "finish_reason": "SUCCESS", "seed": 123}
        image_b64 = result.get("image", "")

        # Build a data URL so media_manager can process it
        media_urls = []
        if image_b64:
            fmt = request.get("output_format", "png")
            data_url = f"data:image/{fmt};base64,{image_b64}"
            media_urls.append(data_url)

        result_data = {
            "_immediate_result": True,
            "_internal_id": internal_id,
            "data": media_urls,
            "seed": result.get("seed"),
            "finish_reason": result.get("finish_reason", ""),
        }
        return internal_id, result_data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        # Synchronous API - check_task should not be called
        # (task_manager handles _immediate_result directly)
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
