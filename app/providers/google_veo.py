import logging
from typing import Any, Dict, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("veo")
class GoogleVeoProvider(BaseProvider):
    """Google Veo 2 video generation adapter via Gemini API.

    Docs: https://ai.google.dev/gemini-api/docs/models/veo-2.0-generate-001
    Pattern: POST generateVideo -> GET operations/{id} poll (Long-Running Operations)
    """

    provider_name = "veo"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "https://generativelanguage.googleapis.com/v1"

    def _headers(self) -> dict:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self.account.api_key,
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/models/veo-2.0-generate-001:generateVideo"

        body = {
            "prompt": {
                "text": request.get("prompt", ""),
            },
            "aspectRatio": request.get("aspect_ratio", "16:9"),
        }
        if request.get("image_url"):
            body["image"] = {"uri": request["image_url"]}
        if request.get("duration"):
            body["durationSeconds"] = request["duration"]
        if request.get("person_generation"):
            body["personGeneration"] = request["person_generation"]

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"Veo API error: {data.get('error', {}).get('message', 'unknown')}",
                status_code=resp.status_code,
                retryable=resp.status_code >= 500,
            )

        operation_name = data.get("name", "")
        return operation_name, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(f"Veo query error: {data.get('error', {}).get('message', 'unknown')}")

        done = data.get("done", False)
        status = TaskStatus.COMPLETED if done else TaskStatus.RUNNING

        details = {}
        if done:
            if "error" in data:
                status = TaskStatus.FAILED
                details["error_message"] = data["error"].get("message", "Generation failed")
            else:
                response_data = data.get("response", {})
                videos = response_data.get("generatedVideos", [])
                urls = []
                for v in videos:
                    video_data = v.get("video", {})
                    if video_data.get("uri"):
                        urls.append(video_data["uri"])
                details["media_urls"] = urls

        return status, details

    async def cancel_task(self, provider_task_id: str) -> bool:
        # Veo uses operations.delete
        url = f"{self.base_url}/{provider_task_id}:cancel"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.post(url, headers=self._headers())
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "pending": TaskStatus.PENDING,
            "running": TaskStatus.RUNNING,
            "done": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
        }
