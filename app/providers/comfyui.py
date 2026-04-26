import json
import logging
from typing import Any, Dict, List, Optional, Tuple

import httpx

from app.models.enums import TaskStatus
from app.providers.base import BaseProvider, ProviderRegistry, ProviderError

logger = logging.getLogger(__name__)


@ProviderRegistry.register("comfyui")
class ComfyUIProvider(BaseProvider):
    """Self-hosted ComfyUI adapter for Stable Diffusion workflows.

    Docs: https://github.com/comfyanonymous/ComfyUI
    Pattern: POST /prompt -> GET /history/{id} poll (or WebSocket)
    Note: ComfyUI uses a queue-based system with prompt IDs.
    """

    provider_name = "comfyui"

    def __init__(self, account):
        super().__init__(account)
        self.base_url = account.base_url or "http://localhost:8188"
        self._client_id = "video-gateway"

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.account.api_key:
            headers["Authorization"] = f"Bearer {self.account.api_key}"
        return headers

    def _build_text_to_image_workflow(self, request: Dict[str, Any]) -> dict:
        """Build a basic text-to-image workflow JSON."""
        return {
            "3": {
                "class_type": "KSampler",
                "inputs": {
                    "seed": request.get("seed", 42),
                    "steps": request.get("steps", 20),
                    "cfg": request.get("cfg_scale", 7.0),
                    "sampler_name": "euler",
                    "scheduler": "normal",
                    "denoise": 1.0,
                    "model": ["4", 0],
                    "positive": ["6", 0],
                    "negative": ["7", 0],
                    "latent_image": ["5", 0],
                },
            },
            "4": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": request.get("checkpoint", "sd_xl_base_1.0.safetensors")}},
            "5": {"class_type": "EmptyLatentImage", "inputs": {"width": 1024, "height": 1024, "batch_size": 1}},
            "6": {"class_type": "CLIPTextEncode", "inputs": {"text": request.get("prompt", ""), "clip": ["4", 1]}},
            "7": {"class_type": "CLIPTextEncode", "inputs": {"text": request.get("negative_prompt", ""), "clip": ["4", 1]}},
            "8": {"class_type": "VAEDecode", "inputs": {"samples": ["3", 0], "vae": ["4", 2]}},
            "9": {"class_type": "SaveImage", "inputs": {"filename_prefix": "video-gateway", "images": ["8", 0]}},
        }

    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        url = f"{self.base_url}/prompt"

        workflow = request.get("workflow")
        if not workflow:
            workflow = self._build_text_to_image_workflow(request)

        body = {
            "prompt": workflow,
            "client_id": self._client_id,
        }

        async with httpx.AsyncClient(timeout=60) as client:
            resp = await client.post(url, json=body, headers=self._headers())
            data = resp.json()

        if resp.status_code >= 400:
            raise ProviderError(
                f"ComfyUI error: {data.get('error', 'unknown')}",
                status_code=resp.status_code,
                retryable=True,
            )

        task_id = data.get("prompt_id", "")
        return task_id, data

    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        url = f"{self.base_url}/history/{provider_task_id}"

        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.get(url, headers=self._headers())
            data = resp.json()

        if resp.status_code == 404 or not data:
            return TaskStatus.RUNNING, {}

        task_data = data.get(provider_task_id, {})
        status_data = task_data.get("status", {})

        completed = status_data.get("completed", False)
        if completed:
            outputs = task_data.get("outputs", {})
            urls = []
            for node_id, node_output in outputs.items():
                images = node_output.get("images", [])
                for img in images:
                    img_url = f"{self.base_url}/view/{img.get('filename', '')}?type={img.get('type', 'output')}"
                    urls.append(img_url)
            return TaskStatus.COMPLETED, {"media_urls": urls}

        return TaskStatus.RUNNING, {}

    async def cancel_task(self, provider_task_id: str) -> bool:
        url = f"{self.base_url}/queue"
        async with httpx.AsyncClient(timeout=30) as client:
            resp = await client.delete(url, json={"prompt_id": provider_task_id}, headers=self._headers())
        return resp.status_code < 400

    def _get_status_mapping(self) -> dict:
        return {
            "pending": TaskStatus.PENDING,
            "processing": TaskStatus.RUNNING,
            "completed": TaskStatus.COMPLETED,
            "failed": TaskStatus.FAILED,
        }
