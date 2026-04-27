import json
import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import async_session_factory
from app.models.enums import TaskStatus, TaskType
from app.models.schemas import GenerateRequest, TaskResponse
from app.models.task import TaskModel
from app.providers.base import BaseProvider, ProviderError, ProviderRegistry
from app.providers.factory import create_provider_for_account
from app.scheduler.engine import scheduler

logger = logging.getLogger(__name__)


class TaskManager:
    """Manages the full lifecycle of generation tasks."""

    async def create_task(self, request: GenerateRequest, client_ip: str = "") -> TaskResponse:
        """Create and submit a generation task.

        Steps:
        1. Select best provider/account via scheduler
        2. Create provider adapter instance
        3. Submit task to provider
        4. Store task in database
        5. Return task info
        """
        # Select provider
        selection = scheduler.select_provider(request.model, request.task_type.value)
        if not selection:
            raise ValueError(
                f"No available provider for model '{request.model}' "
                f"with capability '{request.task_type.value}'. "
                "Check provider configuration and account health."
            )

        provider_runtime, account_instance = selection
        provider_name = provider_runtime.config.name
        account_id = account_instance.account.id

        logger.info(f"Selected provider={provider_name} account={account_id} for model={request.model}")

        # Create provider adapter
        provider = create_provider_for_account(provider_name, account_instance.account)
        if not provider:
            raise ValueError(f"Failed to create provider adapter for: {provider_name}")

        # Prepare request data
        req_data = {
            "model": request.model,
            "prompt": request.prompt,
            "aspect_ratio": request.aspect_ratio,
            "duration": request.duration,
        }
        if request.image_url:
            req_data["image_url"] = request.image_url
        if request.negative_prompt:
            req_data["negative_prompt"] = request.negative_prompt
        if request.fps:
            req_data["fps"] = request.fps
        if request.resolution:
            req_data["resolution"] = request.resolution
        if request.seed is not None:
            req_data["seed"] = request.seed
        if request.webhook_url:
            req_data["webhook_url"] = request.webhook_url
        # Merge extra params
        req_data.update(request.extra_params)

        # Create task record
        task_id = str(uuid.uuid4())
        task = TaskModel(
            id=task_id,
            provider=provider_name,
            account_id=account_id,
            model=request.model,
            request_type=request.task_type.value,
            status=TaskStatus.PENDING.value,
            client_ip=client_ip,
            webhook_url=request.webhook_url or "",
        )
        task.request = req_data

        # Submit to provider
        account_instance.record_request()
        start_time = time.time()
        raw_response = None

        try:
            provider_task_id, raw_response = await provider.submit_task(req_data)

            task.original_task_id = provider_task_id
            task.status = TaskStatus.RUNNING.value
            task.started_at = datetime.now(timezone.utc)
            task.result_metadata = json.dumps({"raw_response": str(raw_response)[:500]})

            logger.info(f"Task {task_id} submitted to {provider_name}, provider_task_id={provider_task_id}")

        except ProviderError as e:
            account_instance.record_completion(success=False)
            task.status = TaskStatus.FAILED.value
            task.error_message = str(e)
            task.completed_at = datetime.now(timezone.utc)
            logger.error(f"Task {task_id} submission failed: {e}")

            # Try failover if retryable
            if e.retryable:
                return await self._failover(request, client_ip, original_error=str(e))

        except Exception as e:
            account_instance.record_completion(success=False)
            task.status = TaskStatus.FAILED.value
            task.error_message = f"Unexpected error: {str(e)}"
            task.completed_at = datetime.now(timezone.utc)
            logger.exception(f"Task {task_id} unexpected error")

        finally:
            elapsed = int((time.time() - start_time) * 1000)
            task.duration_ms = elapsed
            account_instance.record_completion(latency_ms=elapsed, success=task.status != TaskStatus.FAILED.value)

        # Handle synchronous providers (immediate result)
        if raw_response and raw_response.get("_immediate_result"):
            media_urls = raw_response.get("data", [])
            if media_urls:
                local_paths = await media_manager.download_all_media(media_urls, task_id)
                public_urls = [media_manager.get_public_url(p) for p in local_paths]
                task.media_urls_list = public_urls
                task.local_paths_list = local_paths
                task.result_metadata = json.dumps({
                    "original_urls": media_urls,
                    "public_urls": public_urls,
                    "sync_result": True,
                })
                logger.info(f"Task {task_id} completed (sync), media: {len(media_urls)} files")
            task.status = TaskStatus.COMPLETED.value
            task.completed_at = datetime.now(timezone.utc)
            task.progress = 100

        # Save to database
        async with async_session_factory() as session:
            session.add(task)
            await session.commit()

        return self._task_to_response(task)

    async def _failover(self, request: GenerateRequest, client_ip: str, original_error: str) -> TaskResponse:
        """Attempt failover to another provider/account."""
        logger.info(f"Attempting failover for model={request.model}, error={original_error}")

        # Try with different strategy - exclude the failed provider
        selection = scheduler.select_provider(request.model, request.task_type.value)
        if not selection:
            logger.warning("No failover provider available")
            raise ValueError(f"All providers failed: {original_error}")

        return await self.create_task(request, client_ip)

    async def get_task(self, task_id: str) -> Optional[TaskResponse]:
        """Get task by ID."""
        async with async_session_factory() as session:
            result = await session.execute(
                select(TaskModel).where(TaskModel.id == task_id)
            )
            task = result.scalar_one_or_none()
            if not task:
                return None
            return self._task_to_response(task)

    async def list_tasks(
        self,
        status: Optional[str] = None,
        provider: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> Tuple[List[TaskResponse], int]:
        """List tasks with filters."""
        async with async_session_factory() as session:
            query = select(TaskModel)
            count_query = select(TaskModel.id)

            if status:
                query = query.where(TaskModel.status == status)
                count_query = count_query.where(TaskModel.status == status)
            if provider:
                query = query.where(TaskModel.provider == provider)
                count_query = count_query.where(TaskModel.provider == provider)

            # Get total count
            total_result = await session.execute(count_query)
            total = len(total_result.all())

            # Get paginated results
            query = query.order_by(TaskModel.created_at.desc()).offset(offset).limit(limit)
            result = await session.execute(query)
            tasks = result.scalars().all()

            return [self._task_to_response(t) for t in tasks], total

    async def cancel_task(self, task_id: str) -> bool:
        """Cancel a task."""
        async with async_session_factory() as session:
            result = await session.execute(
                select(TaskModel).where(TaskModel.id == task_id)
            )
            task = result.scalar_one_or_none()
            if not task:
                return False

            if task.status in (TaskStatus.COMPLETED.value, TaskStatus.CANCELLED.value):
                return False

            # Try to cancel on provider side
            if task.original_task_id:
                provider = create_provider_for_account(task.provider, None)
                if provider:
                    try:
                        await provider.cancel_task(task.original_task_id)
                    except Exception as e:
                        logger.warning(f"Provider cancel failed: {e}")

            task.status = TaskStatus.CANCELLED.value
            task.completed_at = datetime.now(timezone.utc)
            await session.commit()
            return True

    async def update_task_status(self, task_id: str, status: TaskStatus, **kwargs):
        """Update task status in database."""
        async with async_session_factory() as session:
            result = await session.execute(
                select(TaskModel).where(TaskModel.id == task_id)
            )
            task = result.scalar_one_or_none()
            if not task:
                return

            task.status = status.value
            for key, value in kwargs.items():
                if hasattr(task, key):
                    setattr(task, key, value)

            if status in (TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED):
                task.completed_at = datetime.now(timezone.utc)

            await session.commit()

    def _task_to_response(self, task: TaskModel) -> TaskResponse:
        return TaskResponse(
            id=task.id,
            provider=task.provider,
            model=task.model,
            request_type=task.request_type,
            request=task.request,
            status=TaskStatus(task.status),
            progress=task.progress,
            error_message=task.error_message,
            media_urls=task.media_urls_list,
            result_metadata=json.loads(task.result_metadata) if task.result_metadata else {},
            created_at=task.created_at.isoformat() if task.created_at else None,
            updated_at=task.updated_at.isoformat() if task.updated_at else None,
            started_at=task.started_at.isoformat() if task.started_at else None,
            completed_at=task.completed_at.isoformat() if task.completed_at else None,
            duration_ms=task.duration_ms,
        )


# Global singleton
task_manager = TaskManager()
