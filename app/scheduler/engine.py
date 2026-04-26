import logging
from typing import Dict, Optional, Tuple

from app.config import ProviderConfig, settings
from app.models.enums import LoadBalanceStrategy
from app.scheduler.load_balancer import AccountInstance, LoadBalancer, ProviderRuntime

logger = logging.getLogger(__name__)


class SchedulerEngine:
    """Central scheduling engine that coordinates provider selection, load balancing,
    and failover across all configured providers and accounts."""

    def __init__(self):
        self.load_balancer = LoadBalancer(
            strategy=LoadBalanceStrategy(settings.load_balance_strategy)
        )
        self._initialized = False

    def initialize(self):
        """Load providers from config into the load balancer."""
        for provider_config in settings.providers:
            if provider_config.enabled:
                self.load_balancer.add_provider(provider_config)
                logger.info(f"Loaded provider: {provider_config.name} ({len(provider_config.accounts)} accounts)")
        self._initialized = True
        logger.info(f"Scheduler initialized with {len(self.load_balancer.providers)} providers")

    def select_provider(self, model: str, task_type: str = "text-to-video") -> Optional[Tuple[ProviderRuntime, AccountInstance]]:
        """Select the best provider and account for a task."""
        if not self._initialized:
            self.initialize()

        # Direct model match attempt
        result = self.load_balancer.select(model, task_type)
        if result:
            return result

        # Try with model prefix matching
        for pname, pruntime in self.load_balancer.providers.items():
            if model.startswith(pname) or pname in model:
                result = self.load_balancer.select(model, task_type)
                if result:
                    return result

        return None

    def get_runtime_provider(self, provider_name: str) -> Optional[ProviderRuntime]:
        return self.load_balancer.providers.get(provider_name)

    def get_models(self) -> list:
        models, total, healthy = self.load_balancer.get_model_list()
        return {"models": models, "total_accounts": total, "healthy_accounts": healthy}

    def get_account_health(self) -> list:
        return self.load_balancer.get_account_health()


# Global singleton
scheduler = SchedulerEngine()
