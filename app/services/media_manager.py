import asyncio
import logging
import os
import uuid
from pathlib import Path
from typing import List, Optional

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


class MediaManager:
    """Downloads and manages media files from provider URLs."""

    def __init__(self):
        self.storage_path = Path(settings.media.storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        self.base_url = settings.media.base_url

    async def download_media(self, url: str, task_id: str, index: int = 0) -> Optional[str]:
        """Download a media file from URL to local storage.

        Returns:
            Optional[str]: Local file path, or None if download failed.
        """
        try:
            ext = self._guess_extension(url)
            filename = f"{task_id}_{index}{ext}"
            local_path = self.storage_path / filename

            async with httpx.AsyncClient(timeout=300, follow_redirects=True) as client:
                resp = await client.get(url)
                resp.raise_for_status()

                content_type = resp.headers.get("content-type", "")
                if not ext or ext == ".bin":
                    ext = self._ext_from_content_type(content_type)
                    if ext:
                        filename = f"{task_id}_{index}{ext}"
                        local_path = self.storage_path / filename

                with open(local_path, "wb") as f:
                    f.write(resp.content)

            logger.info(f"Downloaded media: {url} -> {local_path}")
            return str(local_path)

        except Exception as e:
            logger.error(f"Failed to download media from {url}: {e}")
            return None

    async def download_all_media(self, urls: List[str], task_id: str) -> List[str]:
        """Download multiple media files concurrently."""
        tasks = []
        for i, url in enumerate(urls):
            tasks.append(self.download_media(url, task_id, i))

        results = await asyncio.gather(*tasks)
        return [r for r in results if r is not None]

    def get_public_url(self, local_path: str) -> str:
        """Convert local path to publicly accessible URL."""
        rel_path = os.path.relpath(local_path, self.storage_path)
        return f"{self.base_url}/{rel_path.replace(os.sep, '/')}"

    def _guess_extension(self, url: str) -> str:
        """Guess file extension from URL."""
        path = url.split("?")[0].lower()
        for ext in [".mp4", ".webm", ".mov", ".png", ".jpg", ".jpeg", ".gif", ".webp"]:
            if path.endswith(ext):
                return ext
        return ".bin"

    def _ext_from_content_type(self, content_type: str) -> str:
        mapping = {
            "video/mp4": ".mp4",
            "video/webm": ".webm",
            "video/quicktime": ".mov",
            "image/png": ".png",
            "image/jpeg": ".jpg",
            "image/gif": ".gif",
            "image/webp": ".webp",
        }
        return mapping.get(content_type.split(";")[0].strip(), ".bin")


# Global singleton
media_manager = MediaManager()
