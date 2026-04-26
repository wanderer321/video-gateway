import json
import logging

import httpx

from app.config import settings

logger = logging.getLogger(__name__)


class WebhookService:
    """Delivers task completion events to configured webhook URLs."""

    async def deliver(self, webhook_url: str, payload: dict) -> bool:
        """Deliver webhook payload with retries."""
        if not webhook_url:
            return False

        last_error = ""
        for attempt in range(settings.webhook.retry_max):
            try:
                async with httpx.AsyncClient(timeout=30) as client:
                    resp = await client.post(
                        webhook_url,
                        json=payload,
                        headers={"Content-Type": "application/json", "User-Agent": "Video-Gateway/1.0"},
                    )
                    if resp.status_code < 400:
                        logger.info(f"Webhook delivered to {webhook_url} (attempt {attempt + 1})")
                        return True

                    last_error = f"HTTP {resp.status_code}"
                    logger.warning(f"Webhook attempt {attempt + 1} failed: {last_error}")

            except Exception as e:
                last_error = str(e)
                logger.warning(f"Webhook attempt {attempt + 1} error: {last_error}")

            if attempt < settings.webhook.retry_max - 1:
                import asyncio
                await asyncio.sleep(settings.webhook.retry_delay * (2 ** attempt))

        logger.error(f"Webhook failed after {settings.webhook.retry_max} attempts: {last_error}")
        return False

    def build_payload(self, task_id: str, status: str, media_urls: list, metadata: dict) -> dict:
        """Build standardized webhook payload."""
        return {
            "event": "task.completed",
            "task_id": task_id,
            "status": status,
            "media_urls": media_urls,
            "metadata": metadata,
            "version": "1.0",
        }


# Global singleton
webhook_service = WebhookService()
