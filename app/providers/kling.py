import hashlib
import json
import logging
import time
from typing import Any, Dict, Optional, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("kling")
class KlingProvider(BaseProvider):
    """Kling AI (Kuaishou) video generation adapter.

    Docs: https://klingai.com/document-api/apiReference/model/textToVideo
          https://klingai.com/document-api/apiReference/skill
    Models:
      - kling-v2.6 (T2V + I2V)
      - kling-v3-omni (multimodal T2V/I2V + video-edit, native audio, multi-shot)
      - kling-video-o1 (premium video generation)
    Auth: Bearer token (API key directly) or MD5 signature (ak + sk)
    Pattern: POST submit -> GET {task_id} poll
    """

    provider_name = "kling"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api-beijing.klingai.com"
        self.api_key = account.api_key
        self.api_secret = getattr(account, "api_secret", "")

    def _auth_headers(self, method: str, path: str, body: Optional[dict] = None) -> dict:
        """Generate auth headers.

        Uses Bearer token (simple api_key) when api_secret is empty,
        otherwise falls back to MD5 signature for older API compatibility.
        """
        if not self.api_secret:
            return {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {self.api_key}",
            }

        # Legacy MD5 signature method (for older API versions)
        now = str(int(time.time()))
        raw = f"{self.api_key}{self.api_secret}{now}{method.upper()}{path}{json.dumps(body) if body else ''}"
        sign = hashlib.md5(raw.encode()).hexdigest()

        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
            "X-Request-Sign": sign,
            "X-Request-Timestamp": now,
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        model = request.get("model", "kling-v2.6")

        # Route to appropriate endpoint based on model
        if model == "kling-v3-omni":
            return await self._submit_omni(request)
        elif "o1" in model.lower() or "omni" in model.lower():
            return await self._submit_omni(request)
        else:
            return await self._submit_v2(request)

    async def _submit_v2(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """Submit task using v2.x endpoints (text2video / image2video)."""
        has_image = bool(request.get("image_url"))
        path = "/v1/videos/image2video" if has_image else "/v1/videos/text2video"
        url = f"{self.base_url}{path}"

        body: Dict[str, Any] = {
            "model_name": request.get("model", "kling-v2.6"),
            "prompt": request.get("prompt", ""),
            "duration": str(request.get("duration", 5)),
            "mode": request.get("mode", "pro"),
        }
        if request.get("image_url"):
            body["image_url"] = request["image_url"]
        if request.get("negative_prompt"):
            body["negative_prompt"] = request["negative_prompt"]
        if request.get("aspect_ratio"):
            body["aspect_ratio"] = request["aspect_ratio"]
        if request.get("callback_url") or request.get("webhook_url"):
            body["callback_url"] = request.get("callback_url") or request.get("webhook_url")
        if request.get("external_task_id"):
            body["external_task_id"] = request["external_task_id"]

        headers = self._auth_headers("POST", path, body)

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(url, json=body, headers=headers)
                if resp.status_code >= 400:
                    raise ProviderError(
                        f"Kling HTTP {resp.status_code}: {resp.text[:200]}",
                        status_code=resp.status_code,
                        retryable=resp.status_code >= 500,
                    )
                data = resp.json()
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise ProviderError(f"Kling connection failed: {e}", retryable=True)

        if data.get("code") != 0:
            raise ProviderError(
                f"Kling API error: {data.get('message', 'unknown')} (code={data.get('code')})",
                retryable=data.get("code") in (10004, 10005),
            )

        task_id = data["data"]["task_id"]
        return task_id, data

    async def _submit_omni(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """Submit task to Omni (v3-Omni / O1) multimodal endpoint."""
        path = "/v1/videos/omni"
        url = f"{self.base_url}{path}"

        body: Dict[str, Any] = {
            "model_name": request.get("model", "kling-video-o1"),
            "prompt": request.get("prompt", ""),
            "duration": request.get("duration", 5),
            "mode": request.get("mode", "pro"),
        }
        if request.get("aspect_ratio"):
            body["aspect_ratio"] = request["aspect_ratio"]
        if request.get("negative_prompt"):
            body["negative_prompt"] = request["negative_prompt"]
        if request.get("callback_url") or request.get("webhook_url"):
            body["callback_url"] = request.get("callback_url") or request.get("webhook_url")

        # Native audio support (v3-Omni)
        if request.get("sound") is not None:
            body["sound"] = "on" if request["sound"] else "off"
        elif request.get("audio") is not None:
            body["sound"] = "on" if request["audio"] else "off"

        # Multi-shot generation (v3-Omni)
        if request.get("multi_shot"):
            body["multi_shot"] = request["multi_shot"]

        # Image references (first_frame, end_frame)
        if request.get("image_url"):
            body["image_list"] = body.get("image_list", []) + [
                {"image_url": request["image_url"], "refer_type": "first_frame"}
            ]
        if request.get("end_image_url"):
            body["image_list"] = body.get("image_list", []) + [
                {"image_url": request["end_image_url"], "refer_type": "last_frame"}
            ]
        if request.get("image_list"):
            body["image_list"] = request["image_list"]

        # Video references (feature/style reference)
        if request.get("video_url"):
            body["video_list"] = [{"video_url": request["video_url"], "refer_type": request.get("video_refer_type", "feature")}]
        if request.get("video_list"):
            body["video_list"] = request["video_list"]

        # Element/subject reference for character consistency
        if request.get("element_list"):
            body["element_list"] = request["element_list"]

        # Merge any extra params
        for key in ("external_task_id", "watermark_enabled"):
            if key in request:
                body[key] = request[key]

        headers = self._auth_headers("POST", path, body)

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(url, json=body, headers=headers)
                if resp.status_code >= 400:
                    raise ProviderError(
                        f"Kling Omni HTTP {resp.status_code}: {resp.text[:200]}",
                        status_code=resp.status_code,
                        retryable=resp.status_code >= 500,
                    )
                data = resp.json()
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise ProviderError(f"Kling Omni connection failed: {e}", retryable=True)

        if data.get("code") != 0:
            raise ProviderError(
                f"Kling Omni API error: {data.get('message', 'unknown')} (code={data.get('code')})",
                retryable=data.get("code") in (10004, 10005, 6001094),
            )

        task_id = data["data"]["task_id"]
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        # Try text2video path first; if not found, try omni path
        paths = [
            f"/v1/videos/text2video/{provider_task_id}",
            f"/v1/videos/omni/{provider_task_id}",
        ]

        for path in paths:
            url = f"{self.base_url}{path}"
            headers = self._auth_headers("GET", path)

            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    resp = await client.get(url, headers=headers)
                    data = resp.json()

                if data.get("code") == 0:
                    result = data["data"]
                    raw_status = result.get("task_status", "")
                    status = self.normalize_status(raw_status)

                    details: Dict[str, Any] = {"progress": 0}
                    if status == TaskStatus.COMPLETED:
                        videos = result.get("task_result", {}).get("videos", [])
                        details["media_urls"] = [v.get("url") for v in videos if v.get("url")]
                    elif status == TaskStatus.FAILED:
                        details["error_message"] = result.get("task_status_msg", "Unknown error")

                    return status, details
            except Exception:
                continue

        raise ProviderError(f"Kling: task {provider_task_id} not found on any endpoint")

    async def cancel_task(self, provider_task_id: str) -> bool:
        # Try cancel on all possible endpoints
        paths = [
            f"/v1/videos/text2video/{provider_task_id}/cancel",
            f"/v1/videos/omni/{provider_task_id}/cancel",
        ]

        for path in paths:
            url = f"{self.base_url}{path}"
            headers = self._auth_headers("POST", path)
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    resp = await client.post(url, headers=headers)
                    data = resp.json()
                if data.get("code") == 0:
                    return True
            except Exception:
                continue

        return False

    def _get_status_mapping(self) -> dict:
        return {
            "submitted": TaskStatus.PENDING,
            "pending": TaskStatus.PENDING,
            "processing": TaskStatus.RUNNING,
            "running": TaskStatus.RUNNING,
            "succeed": TaskStatus.COMPLETED,
            "success": TaskStatus.COMPLETED,
            "completed": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
        }
