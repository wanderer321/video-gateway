import logging
from typing import Any, Dict, List, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("seedance")
class SeedanceProvider(BaseProvider):
    """ByteDance Seedance (火山方舟) video generation adapter.

    Docs: https://www.volcengine.com/docs/82379/1520757
    API: POST /api/v3/contents/generations/tasks -> GET /api/v3/contents/generations/tasks/{id}
    Auth: Bearer API Key
    Models:
      - doubao-seedance-2-0-260128 (Seedance 2.0, 4-15s, up to 1080p)
      - doubao-seedance-2-0-fast-260128 (Seedance 2.0 Fast)
      - doubao-seedance-1-5-pro-251215
    """

    provider_name = "seedance"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://ark.cn-beijing.volces.com"

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/api/v3/contents/generations/tasks"

        # Build content array (supports text + optional images/videos/audio)
        content: List[Dict[str, Any]] = [{"type": "text", "text": request.get("prompt", "")}]

        # Single reference image (backwards compatible)
        if request.get("image_url"):
            content.append({
                "type": "image_url",
                "image_url": {"url": request["image_url"]},
                "role": "reference_image",
            })

        # Multiple reference images
        if request.get("image_urls"):
            for img_url in request["image_urls"]:
                content.append({
                    "type": "image_url",
                    "image_url": {"url": img_url},
                    "role": "reference_image",
                })

        body: Dict[str, Any] = {
            "model": request.get("model", "doubao-seedance-1-5-pro-251215"),
            "content": content,
            "duration": request.get("duration", 5),
            "ratio": request.get("aspect_ratio", "16:9"),
            "seed": request.get("seed", -1),
            "watermark": request.get("watermark", False),
        }

        # Audio generation (Seedance 2.0 feature)
        if request.get("generate_audio"):
            body["generate_audio"] = True

        # Resolution: "480p", "720p", "1080p"
        if request.get("resolution"):
            body["resolution"] = request["resolution"]

        # Flex mode (offline inference, 50% cost)
        if request.get("mode"):
            body["mode"] = request["mode"]

        if request.get("callback_url"):
            body["callback_url"] = request["callback_url"]

        headers = {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(url, json=body, headers=headers)
                if resp.status_code >= 400:
                    raise ProviderError(
                        f"Seedance HTTP {resp.status_code}: {resp.text[:200]}",
                        status_code=resp.status_code,
                        retryable=resp.status_code >= 500,
                    )
                data = resp.json()
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise ProviderError(f"Seedance connection failed: {e}", retryable=True)

        if "id" not in data:
            raise ProviderError(
                f"Seedance API error: {data.get('error', {}).get('message', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data["id"]
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/api/v3/contents/generations/tasks/{provider_task_id}"
        headers = {"Authorization": f"Bearer {self.account.api_key}"}

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.get(url, headers=headers)
                if resp.status_code >= 400:
                    raise ProviderError(
                        f"Seedance query HTTP {resp.status_code}: {resp.text[:200]}",
                        retryable=resp.status_code >= 500,
                    )
                data = resp.json()
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise ProviderError(f"Seedance query connection failed: {e}", retryable=True)

        raw_status = data.get("status", "")
        status = self.normalize_status(raw_status)

        details: Dict[str, Any] = {"progress": 0}
        if status == TaskStatus.COMPLETED:
            video_url = data.get("content", {}).get("video_url", "")
            if video_url:
                details["media_urls"] = [video_url]
        elif status == TaskStatus.FAILED:
            error = data.get("error", {})
            details["error_message"] = error.get("message", "Unknown error")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/api/v3/contents/generations/tasks/{provider_task_id}/cancel"
        headers = {"Authorization": f"Bearer {self.account.api_key}"}

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(url, headers=headers)
                return resp.status_code < 400
        except Exception as e:
            logger.warning(f"Seedance cancel failed: {e}")
            return False

    def _get_status_mapping(self) -> dict:
        return {
            "queued": TaskStatus.PENDING,
            "running": TaskStatus.RUNNING,
            "cancelled": TaskStatus.CANCELLED,
            "succeeded": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
            "expired": TaskStatus.FAILED,
        }
