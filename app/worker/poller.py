import asyncio
import json
import logging
import time
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select

from app.database import async_session_factory
from app.models.enums import TaskStatus
from app.models.task import TaskModel
from app.providers.factory import create_provider_for_account
from app.services.media_manager import media_manager
from app.services.webhook import webhook_service

logger = logging.getLogger(__name__)


class TaskPoller:
    """Background worker that polls provider APIs for task status updates.

    For each RUNNING task, it checks the provider and:
    - Updates status on completion/failure
    - Downloads media files on success
    - Delivers webhook if configured
    """

    def __init__(self, interval_seconds: int = 10, max_concurrent: int = 50):
        self.interval_seconds = interval_seconds
        self.max_concurrent = max_concurrent
        self._running = False
        self._semaphore: Optional[asyncio.Semaphore] = None

    async def start(self):
        """Start the polling loop."""
        self._running = True
        self._semaphore = asyncio.Semaphore(self.max_concurrent)
        logger.info(f"Task poller started (interval={self.interval_seconds}s, max_concurrent={self.max_concurrent})")

        while self._running:
            try:
                await self._poll_cycle()
            except Exception as e:
                logger.exception(f"Poll cycle error: {e}")

            await asyncio.sleep(self.interval_seconds)

    async def stop(self):
        """Stop the polling loop."""
        self._running = False
        logger.info("Task poller stopped")

    async def _poll_cycle(self):
        """One polling cycle - check all RUNNING tasks and update them."""
        async with async_session_factory() as session:
            result = await session.execute(
                select(TaskModel)
                .where(TaskModel.status == TaskStatus.RUNNING.value)
                .limit(self.max_concurrent)
            )
            tasks = result.scalars().all()

        if not tasks:
            return

        logger.debug(f"Polling {len(tasks)} running tasks")
        tasks_to_process = []

        for task in tasks:
            if not task.original_task_id or not task.provider:
                continue
            tasks_to_process.append(task)

        # Process tasks concurrently with semaphore
        async def process(task):
            async with self._semaphore:
                await self._check_single_task(task)

        await asyncio.gather(*[process(t) for t in tasks_to_process])

    async def _check_single_task(self, task: TaskModel):
        """Check and update a single task's status."""
        provider = create_provider_for_account(task.provider, None)
        if not provider:
            logger.warning(f"No provider found for task {task.id} (provider={task.provider})")
            return

        try:
            status, details = await provider.check_task(task.original_task_id)
        except Exception as e:
            logger.warning(f"Failed to check task {task.id}: {e}")
            return

        update_data = {}
        if status == TaskStatus.COMPLETED:
            # Download media files
            media_urls = details.get("media_urls", [])
            if media_urls:
                local_paths = await media_manager.download_all_media(media_urls, task.id)
                public_urls = [media_manager.get_public_url(p) for p in local_paths]
                update_data["media_urls_list"] = public_urls
                update_data["local_paths_list"] = local_paths
                update_data["result_metadata"] = json.dumps({
                    "original_urls": media_urls,
                    "public_urls": public_urls,
                })

            update_data["status"] = TaskStatus.COMPLETED.value
            update_data["completed_at"] = datetime.now(timezone.utc)
            update_data["progress"] = 100

            logger.info(f"Task {task.id} completed, media: {len(media_urls)} files")

            # Deliver webhook
            if task.webhook_url:
                payload = webhook_service.build_payload(
                    task_id=task.id,
                    status="completed",
                    media_urls=public_urls if media_urls else media_urls,
                    metadata={"provider": task.provider, "model": task.model},
                )
                delivered = await webhook_service.deliver(task.webhook_url, payload)
                update_data["webhook_delivered"] = delivered

        elif status == TaskStatus.FAILED:
            update_data["status"] = TaskStatus.FAILED.value
            update_data["error_message"] = details.get("error_message", "Unknown error")
            update_data["completed_at"] = datetime.now(timezone.utc)
            logger.warning(f"Task {task.id} failed: {update_data['error_message']}")

        elif status == TaskStatus.RUNNING:
            progress = details.get("progress", 0)
            if progress:
                update_data["progress"] = progress

        # Update database
        if update_data:
            async with async_session_factory() as session:
                result = await session.execute(
                    select(TaskModel).where(TaskModel.id == task.id)
                )
                db_task = result.scalar_one_or_none()
                if db_task:
                    for key, value in update_data.items():
                        setattr(db_task, key, value)
                    await session.commit()


# Global singleton
task_poller = TaskPoller()
