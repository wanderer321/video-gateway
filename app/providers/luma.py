import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("luma")
class LumaProvider(BaseProvider):
    """Luma Dream Machine (Ray2) video generation adapter.

    Docs: https://docs.lumalabs.ai/
    API Base: https://api.lumalabs.ai/dream-machine/v1/
    Pattern: POST /v1/generations -> GET /v1/generations/{id} poll
    Models: ray-2 (quality), ray-flash-2 (speed)
    Features: camera motion, audio, upscaling, loop, keyframes
    """

    provider_name = "luma"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api.lumalabs.ai/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/generations"

        model = request.get("model", "ray-2")
        body: Dict[str, Any] = {
            "model": model,
            "prompt": request.get("prompt", ""),
            "aspect_ratio": request.get("aspect_ratio", "16:9"),
            "duration": f'{request.get("duration", 5)}s',
        }

        # Image-to-video via keyframes
        if request.get("image_url"):
            body["keyframes"] = {
                "frame0": {"type": "image", "url": request["image_url"]}
            }

        # End frame (for interpolation between two images)
        if request.get("end_image_url"):
            if "keyframes" not in body:
                body["keyframes"] = {}
            body["keyframes"]["frame1"] = {"type": "image", "url": request["end_image_url"]}

        # Webhook
        webhook_url = request.get("webhook_url") or request.get("callback_url")
        if webhook_url:
            body["callback_url"] = webhook_url

        # Loop
        if request.get("loop"):
            body["loop"] = True

        # Resolution: 540p, 720p, 1080p, 4k
        resolution = request.get("resolution", "")
        if resolution:
            body["resolution"] = resolution

        # Camera motion (list available motions via GET /generations/camera_motion/list)
        if request.get("camera_motion"):
            body["camera_motion"] = request["camera_motion"]

        # Audio generation
        if request.get("audio") is not None:
            body["audio"] = request["audio"]

        # Generation type: video, image
        if request.get("generation_type"):
            body["generation_type"] = request["generation_type"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Luma API error: {data.get('error', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/generations/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"Luma query error: {data.get('error', 'unknown')}")

        raw_status = data.get("state", "")
        status = self.normalize_status(raw_status)

        details: Dict[str, Any] = {}
        if status == TaskStatus.COMPLETED:
            video_url = data.get("video_url") or (data.get("video", {}) or {}).get("url", "")
            details["media_urls"] = [video_url] if video_url else []
            # Also check for assets array
            assets = data.get("assets", {})
            if not video_url and assets:
                urls = []
                for v in assets.get("video", []):
                    if isinstance(v, dict) and v.get("url"):
                        urls.append(v["url"])
                details["media_urls"] = urls
        elif status == TaskStatus.FAILED:
            details["error_message"] = data.get("failure_reason", "Unknown error")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/generations/{provider_task_id}/cancel"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=self._headers())
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "queued": TaskStatus.PENDING,
            "dreaming": TaskStatus.RUNNING,
            "processing": TaskStatus.RUNNING,
            "completed": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
        }
