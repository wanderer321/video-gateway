import hashlib
import json
import logging
import time
import uuid
from typing import Any, Dict, Optional, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("kling")
class KlingProvider(BaseProvider):
    """Kling AI (Kuaishou) video generation adapter.

    Docs: https://www.klingai.com/document-api/
    Pattern: POST submit -> GET {task_id} poll
    """

    provider_name = "kling"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://api-beijing.klingai.com"

    def _sign_request(self, method: str, path: str, body: Optional[dict] = None) -> dict:
        """Generate Kling API signature."""
        ak = self.account.api_key
        sk = self.account.api_secret
        now = str(int(time.time()))

        params = {
            "ak": ak,
            "sk": sk,
            "method": method.upper(),
            "path": path,
            "timestamp": now,
            "body": json.dumps(body) if body else "",
        }

        raw = f"{params['ak']}{params['sk']}{params['timestamp']}{params['method']}{params['path']}{params['body']}"
        sign = hashlib.md5(raw.encode()).hexdigest()

        return {
            "Content-Type": "application/json",
            "Authorization": f"Bearer {ak}",
            "X-Request-Sign": sign,
            "X-Request-Timestamp": now,
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        path = "/v1/videos/text2video"
        url = f"{self.base_url}{path}"

        body = {
            "model_name": request.get("model", "kling-v2.6"),
            "prompt": request.get("prompt", ""),
            "duration": request.get("duration", 5),
            "mode": "pro",
        }
        if request.get("image_url"):
            body["image_url"] = request["image_url"]
        if request.get("negative_prompt"):
            body["negative_prompt"] = request["negative_prompt"]
        if request.get("aspect_ratio"):
            body["aspect_ratio"] = request["aspect_ratio"]
        if request.get("callback_url"):
            body["callback_url"] = request["callback_url"]

        headers = self._sign_request("POST", path, body)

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
                f"Kling API error: {data.get('message', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        task_id = data["data"]["task_id"]
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        path = f"/v1/videos/text2video/{provider_task_id}"
        url = f"{self.base_url}{path}"

        headers = self._sign_request("GET", path)

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=headers)
            data = resp.json()

        if data.get("code") != 0:
            raise ProviderError(f"Kling query error: {data.get('message', 'unknown')}")

        result = data["data"]
        raw_status = result.get("task_status", "")
        status = self.normalize_status(raw_status)

        details = {"progress": 0}
        if status == TaskStatus.COMPLETED:
            videos = result.get("task_result", {}).get("videos", [])
            details["media_urls"] = [v.get("url") for v in videos if v.get("url")]
        elif status == TaskStatus.FAILED:
            details["error_message"] = result.get("task_status_msg", "Unknown error")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        path = f"/v1/videos/text2video/{provider_task_id}/cancel"
        url = f"{self.base_url}{path}"
        headers = self._sign_request("POST", path)

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=headers)
            data = resp.json()

        return data.get("code") == 0

    def _get_status_mapping(self) -> dict:
        return {
            "submitted": TaskStatus.PENDING,
            "processing": TaskStatus.RUNNING,
            "succeed": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
        }
