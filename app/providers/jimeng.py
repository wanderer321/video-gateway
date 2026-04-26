import hashlib
import hmac
import json
import logging
import time
import uuid
from typing import Any, Dict, Optional, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


def _hmac_sha256(key: bytes, msg: str) -> bytes:
    return hmac.new(key, msg.encode("utf-8"), hashlib.sha256).digest()


def _sha256_hex(msg: str) -> str:
    return hashlib.sha256(msg.encode("utf-8")).hexdigest()


def _build_volcengine_v4_signature(
    method: str,
    url: str,
    query_params: Dict[str, str],
    headers: Dict[str, str],
    body: str,
    access_key: str,
    secret_key: str,
    region: str,
    service: str,
) -> Dict[str, str]:
    """Build Volcengine V4 signature headers.

    Reference: Volcengine Signature V4 (similar to AWS Signature V4)
    """
    algorithm = "AWS4-HMAC-SHA256"
    now = time.time()
    tz = time.gmtime(now)
    timestamp = time.strftime("%Y%m%dT%H%M%SZ", tz)
    date_str = time.strftime("%Y%m%d", tz)

    # 1. Canonical Request
    canonical_uri = "/"
    canonical_qs = "&".join(
        f"{k}={v}" for k, v in sorted(query_params.items())
    )
    canonical_headers = "".join(
        f"{k.lower()}:{v.strip()}\n"
        for k, v in sorted(headers.items())
    )
    signed_headers = ";".join(sorted(h.lower() for h in headers))
    hashed_payload = _sha256_hex(body)

    canonical_request = (
        f"{method}\n"
        f"{canonical_uri}\n"
        f"{canonical_qs}\n"
        f"{canonical_headers}\n"
        f"{signed_headers}\n"
        f"{hashed_payload}"
    )

    # 2. String to Sign
    credential_scope = f"{date_str}/{region}/{service}/aws4_request"
    hashed_canonical = _sha256_hex(canonical_request)
    string_to_sign = (
        f"{algorithm}\n"
        f"{timestamp}\n"
        f"{credential_scope}\n"
        f"{hashed_canonical}"
    )

    # 3. Signing Key
    k_secret = ("AWS4" + secret_key).encode("utf-8")
    k_date = _hmac_sha256(k_secret, date_str)
    k_region = _hmac_sha256(k_date, region)
    k_service = _hmac_sha256(k_region, service)
    k_signing = _hmac_sha256(k_service, "aws4_request")

    # 4. Signature
    signature = hmac.new(k_signing, string_to_sign.encode("utf-8"), hashlib.sha256).hexdigest()

    # 5. Authorization header
    authorization = (
        f"{algorithm} Credential={access_key}/{credential_scope}, "
        f"SignedHeaders={signed_headers}, Signature={signature}"
    )

    result = dict(headers)
    result["X-Date"] = timestamp
    result["Authorization"] = authorization
    return result


@ProviderRegistry.register("jimeng")
class JimengProvider(BaseProvider):
    """Jimeng AI (即梦) video generation adapter.

    Docs: 即梦AI-视频生成3.0 Pro-接口文档
    Pattern: POST (CVSync2AsyncSubmitTask) -> GET (CVSync2AsyncQueryTask) poll
    Auth: Volcengine V4 Signature (HMAC-SHA256)
    """

    provider_name = "jimeng"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://visual.volcengineapi.com"
        self.access_key = account.api_key
        self.secret_key = getattr(account, "api_secret", "")
        self.region = "cn-north-1"
        self.service = "cv"

    def _sign_v4(
        self,
        method: str,
        query_params: Dict[str, str],
        body: Optional[dict] = None,
        extra_headers: Optional[Dict[str, str]] = None,
    ) -> Dict[str, str]:
        headers = {"Content-Type": "application/json", "Host": "visual.volcengineapi.com"}
        if extra_headers:
            headers.update(extra_headers)
        body_str = json.dumps(body, separators=(",", ":")) if body else ""
        return _build_volcengine_v4_signature(
            method=method,
            url=self.base_url,
            query_params=query_params,
            headers=headers,
            body=body_str,
            access_key=self.access_key,
            secret_key=self.secret_key,
            region=self.region,
            service=self.service,
        )

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        query_params = {
            "Action": "CVSync2AsyncSubmitTask",
            "Version": "2022-08-31",
        }

        body: Dict[str, Any] = {
            "req_key": "jimeng_ti2v_v30_pro",
            "prompt": request.get("prompt", ""),
            "aspect_ratio": request.get("aspect_ratio", "16:9"),
            "seed": request.get("seed", -1),
        }

        frames = self._duration_to_frames(request.get("duration", 5))
        body["frames"] = frames

        if request.get("image_url"):
            body["image_urls"] = [request["image_url"]]

        headers = self._sign_v4("POST", query_params, body)
        url = f"{self.base_url}/"

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.post(url, params=query_params, json=body, headers=headers)
                if resp.status_code >= 400:
                    raise ProviderError(
                        f"Jimeng HTTP {resp.status_code}: {resp.text[:200]}",
                        status_code=resp.status_code,
                        retryable=resp.status_code >= 500,
                    )
                data = resp.json()
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise ProviderError(f"Jimeng connection failed: {e}", retryable=True)

        if data.get("code") != 10000:
            raise ProviderError(
                f"Jimeng API error: {data.get('message', 'unknown')} (code={data.get('code')})",
                retryable=data.get("code") in (50500, 50501),
            )

        task_id = str(data.get("data", {}).get("task_id", ""))
        if not task_id:
            raise ProviderError("Jimeng: no task_id in response")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        query_params = {
            "Action": "CVSync2AsyncQueryTask",
            "Version": "2022-08-31",
        }
        body = {
            "req_key": "jimeng_ti2v_v30_pro",
            "task_id": provider_task_id,
        }

        headers = self._sign_v4("POST", query_params, body)
        url = f"{self.base_url}/"

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(url, params=query_params, json=body, headers=headers)
                if resp.status_code >= 400:
                    raise ProviderError(
                        f"Jimeng query HTTP {resp.status_code}: {resp.text[:200]}",
                        retryable=resp.status_code >= 500,
                    )
                data = resp.json()
        except (httpx.ConnectError, httpx.TimeoutException) as e:
            raise ProviderError(f"Jimeng query connection failed: {e}", retryable=True)

        if data.get("code") != 10000:
            raise ProviderError(f"Jimeng query error: {data.get('message', 'unknown')}")

        result = data.get("data", {})
        raw_status = result.get("status", "")
        status = self.normalize_status(raw_status)

        details = {"progress": 0}
        if status == TaskStatus.COMPLETED:
            video_url = result.get("video_url", "")
            if video_url:
                details["media_urls"] = [video_url]
        elif status == TaskStatus.FAILED:
            details["error_message"] = result.get("error_message", "Unknown error")

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        query_params = {
            "Action": "CVSync2AsyncCancelTask",
            "Version": "2022-08-31",
        }
        body = {
            "req_key": "jimeng_ti2v_v30_pro",
            "task_id": provider_task_id,
        }
        headers = self._sign_v4("POST", query_params, body)

        try:
            async with httpx.AsyncClient(timeout=30) as client:
                resp = await client.post(
                    f"{self.base_url}/", params=query_params, json=body, headers=headers
                )
                data = resp.json()
                return data.get("code") == 10000
        except Exception as e:
            logger.warning(f"Jimeng cancel failed: {e}")
            return False

    def _duration_to_frames(self, duration: int) -> int:
        """Convert duration in seconds to frames (24fps, frames = 24*n + 1)."""
        if duration <= 0:
            return 121
        # Valid values: 121 (5s) or 241 (10s)
        n = max(1, min(duration, 10))
        return 24 * n + 1

    def _get_status_mapping(self) -> dict:
        return {
            "in_queue": TaskStatus.PENDING,
            "generating": TaskStatus.RUNNING,
            "done": TaskStatus.COMPLETED,
            "not_found": TaskStatus.FAILED,
            "expired": TaskStatus.FAILED,
        }
