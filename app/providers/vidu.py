import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("vidu")
class ViduProvider(BaseProvider):
    """Vidu (生数科技) video generation adapter via 阿里云百炼 API.

    Docs:
      - https://help.aliyun.com/zh/model-studio/vidu-image-to-video-api-reference
      - https://help.aliyun.com/zh/model-studio/vidu-reference-to-video-api-reference
    Models:
      - vidu/viduq3-pro_img2video     (Q3 Pro, I2V, up to 16s, 1080P, audio)
      - vidu/viduq3-turbo_img2video   (Q3 Turbo, I2V, up to 12s, 1080P, audio)
      - vidu/viduq2-pro_img2video     (Q2 Pro, I2V, up to 10s, 1080P)
      - vidu/viduq2-turbo_img2video   (Q2 Turbo, I2V, up to 10s, 720P)
      - vidu/viduq2-pro_reference2video  (Q2 Pro, Ref2V, 1-7 ref images)
      - vidu/viduq2-turbo_reference2video (Q2 Turbo, Ref2V, 1-7 ref images)
    Pattern: POST (async) -> GET /tasks/{id} poll
    Auth: Bearer token (DashScope API Key)
    """

    provider_name = "vidu"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://dashscope.aliyuncs.com/api/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.account.api_key}",
            "X-DashScope-Async": "enable",
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/services/aigc/video-generation/video-synthesis"
        model = request.get("model", "vidu/viduq2-pro_img2video")

        body: Dict[str, Any] = {
            "model": model,
            "input": {
                "prompt": request.get("prompt", ""),
            },
            "parameters": {
                "duration": request.get("duration", 5),
                "resolution": request.get("resolution", "720P"),
            },
        }

        # Image reference support (I2V or reference-to-video)
        if request.get("image_url"):
            if "reference2video" in model or "ref2v" in model:
                # Reference-to-video: can use 1-7 reference images
                body["input"]["images"] = [request["image_url"]]
            else:
                # Image-to-video: first frame image URL
                body["input"]["image_url"] = request["image_url"]

        # Additional reference images (for reference-to-video models)
        if request.get("image_list"):
            body["input"]["images"] = request["image_list"]

        # Q3 models support native audio
        if "q3" in model.lower() and request.get("audio") is not None:
            body["parameters"]["audio"] = request["audio"]

        # Aspect ratio
        if request.get("aspect_ratio"):
            body["parameters"]["ratio"] = request["aspect_ratio"]

        # Seed for reproducibility
        if request.get("seed") is not None:
            body["parameters"]["seed"] = request["seed"]

        # Watermark
        if request.get("watermark") is not None:
            body["parameters"]["watermark"] = request["watermark"]

        # Webhook
        webhook_url = request.get("webhook_url") or request.get("callback_url")
        if webhook_url:
            body["parameters"]["callback_url"] = webhook_url

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Vidu API error: {data.get('message', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data.get("output", {}).get("task_id", "")
        if not task_id:
            raise ProviderError("Vidu: no task_id in response")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/tasks/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers={"Authorization": f"Bearer {self.account.api_key}"})
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"Vidu query error: {data.get('message', 'unknown')}")

        output = data.get("output", {})
        raw_status = output.get("task_status", "")
        status = self.normalize_status(raw_status)

        details: Dict[str, Any] = {}
        if status == TaskStatus.COMPLETED:
            video_url = output.get("video_url", "")
            results = output.get("results", [])
            urls = []
            if video_url:
                urls.append(video_url)
            for r in results if isinstance(results, list) else []:
                if isinstance(r, dict) and r.get("url"):
                    urls.append(r["url"])
            details["media_urls"] = urls
        elif status == TaskStatus.FAILED:
            details["error_message"] = output.get("message", "Generation failed")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/tasks/{provider_task_id}/cancel"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers={"Authorization": f"Bearer {self.account.api_key}"})
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "pending": TaskStatus.PENDING,
            "running": TaskStatus.RUNNING,
            "failed": TaskStatus.FAILED,
            "succeeded": TaskStatus.COMPLETED,
            "canceled": TaskStatus.CANCELLED,
        }
