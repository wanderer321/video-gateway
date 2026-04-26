import json
import logging
import time
import uuid
from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional, Tuple

from app.config import AccountConfig
from app.models.enums import TaskStatus

logger = logging.getLogger(__name__)


class ProviderError(Exception):
    """Base exception for provider errors."""
    def __init__(self, message: str, status_code: int = 500, retryable: bool = True):
        super().__init__(message)
        self.status_code = status_code
        self.retryable = retryable


class RateLimitError(ProviderError):
    """Provider returned 429 rate limit."""
    def __init__(self, message: str = "Rate limit exceeded", retry_after: int = 10):
        super().__init__(message, status_code=429, retryable=True)
        self.retry_after = retry_after


class AuthError(ProviderError):
    """Authentication/Authorization error."""
    def __init__(self, message: str = "Authentication failed"):
        super().__init__(message, status_code=401, retryable=False)


class TaskNotFoundError(ProviderError):
    """Task not found on provider side."""
    def __init__(self, message: str = "Task not found"):
        super().__init__(message, status_code=404, retryable=False)


class BaseProvider(ABC):
    """Abstract base class for all provider adapters.

    Each provider adapter implements the unified interface for:
    - Submitting generation tasks
    - Checking task status
    - Cancelling tasks
    - Mapping status values
    """

    def __init__(self, account: AccountConfig):
        self.account = account
        self.name = account.id
        # provider_name is set by ProviderRegistry.register decorator on the class

    @abstractmethod
    async def submit_task(self, request: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """Submit a generation task to the provider.

        Returns:
            Tuple[str, Dict]: (provider_task_id, raw_response)
        """
        ...

    @abstractmethod
    async def check_task(self, provider_task_id: str) -> Tuple[TaskStatus, Dict[str, Any]]:
        """Check the status of a task on the provider side.

        Returns:
            Tuple[TaskStatus, Dict]: (unified_status, status_details)
            status_details may contain 'media_urls', 'progress', 'error_message'
        """
        ...

    @abstractmethod
    async def cancel_task(self, provider_task_id: str) -> bool:
        """Cancel a task on the provider side."""
        ...

    async def get_models(self) -> List[Dict[str, Any]]:
        """Get list of available models from this provider/account."""
        return []

    def normalize_status(self, raw_status: str) -> TaskStatus:
        """Map provider-specific status to unified TaskStatus."""
        mapping = self._get_status_mapping()
        return mapping.get(raw_status.lower(), TaskStatus.RUNNING)

    def _get_status_mapping(self) -> Dict[str, TaskStatus]:
        """Provider-specific status mapping. Override in subclass."""
        return {}

    def make_request_data(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Convert unified request params to provider-specific format."""
        return params


class ProviderRegistry:
    """Registry for creating provider instances from config."""

    _provider_classes: Dict[str, type] = {}

    @classmethod
    def register(cls, name: str):
        """Decorator to register a provider class."""
        def wrapper(provider_cls: type):
            cls._provider_classes[name] = provider_cls
            provider_cls.provider_name = name  # type: ignore
            return provider_cls
        return wrapper

    @classmethod
    def create(cls, provider_name: str, account: AccountConfig) -> Optional[BaseProvider]:
        """Create a provider instance for the given account."""
        provider_class = cls._provider_classes.get(provider_name)
        if not provider_class:
            logger.warning(f"No provider class registered for: {provider_name}")
            return None
        return provider_class(account)

    @classmethod
    def get_provider_names(cls) -> List[str]:
        return list(cls._provider_classes.keys())
