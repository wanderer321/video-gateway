import random
import time
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from app.config import AccountConfig, ProviderConfig
from app.models.enums import LoadBalanceStrategy
from app.scheduler.circuit_breaker import CircuitBreaker


class AccountInstance:
    """Runtime account wrapper with circuit breaker and metrics."""

    def __init__(self, account: AccountConfig, provider: str):
        self.account = account
        self.provider = provider
        self.circuit_breaker = CircuitBreaker()
        self.active_tasks = 0
        self.total_tasks = 0
        self.failed_tasks = 0
        self.latencies: List[float] = []
        self.current_minute_requests = 0
        self.current_day_requests = 0
        self.last_request_time = 0.0
        self.rate_limit_reset_time = time.time()

    @property
    def avg_latency_ms(self) -> Optional[int]:
        if not self.latencies:
            return None
        return int(sum(self.latencies) / len(self.latencies))

    @property
    def is_healthy(self) -> bool:
        if not self.account.enabled:
            return False
        return self.circuit_breaker.allow_request()

    @property
    def available_quota(self) -> Tuple[int, int]:
        """Return (remaining_rpm, remaining_daily)."""
        rpm_remaining = max(0, self.account.rate_limit.rpm - self.current_minute_requests)
        daily_remaining = max(0, self.account.rate_limit.daily - self.current_day_requests)
        return rpm_remaining, daily_remaining

    def record_request(self):
        self.active_tasks += 1
        self.total_tasks += 1
        self.current_minute_requests += 1
        self.current_day_requests += 1
        self.last_request_time = time.time()

    def record_completion(self, latency_ms: float = 0, success: bool = True):
        self.active_tasks -= 1
        if success:
            self.circuit_breaker.record_success()
            if latency_ms > 0:
                self.latencies.append(latency_ms)
                # Keep only last 100 latencies
                if len(self.latencies) > 100:
                    self.latencies = self.latencies[-100:]
        else:
            self.failed_tasks += 1
            self.circuit_breaker.record_failure()


class ProviderRuntime:
    """Runtime provider wrapper with account instances."""

    def __init__(self, config: ProviderConfig):
        self.config = config
        self.accounts: Dict[str, AccountInstance] = {}
        for acct in config.accounts:
            if acct.enabled:
                self.accounts[acct.id] = AccountInstance(acct, config.name)

    @property
    def healthy_accounts(self) -> List[AccountInstance]:
        return [a for a in self.accounts.values() if a.is_healthy]

    @property
    def has_healthy_accounts(self) -> bool:
        return any(a.is_healthy for a in self.accounts.values())


class LoadBalancer:
    """Load balancing across multiple providers and accounts."""

    def __init__(self, strategy: LoadBalanceStrategy = LoadBalanceStrategy.WEIGHTED_ROUND_ROBIN):
        self.strategy = strategy
        self.providers: Dict[str, ProviderRuntime] = {}
        self._rr_index: Dict[str, int] = defaultdict(int)

    def add_provider(self, config: ProviderConfig):
        self.providers[config.name] = ProviderRuntime(config)

    def remove_provider(self, name: str):
        self.providers.pop(name, None)

    def select(self, model: str, required_capability: str = "text-to-video") -> Optional[Tuple[ProviderRuntime, AccountInstance]]:
        """Select the best provider and account for the given model/capability."""
        strategy_map = {
            LoadBalanceStrategy.WEIGHTED_ROUND_ROBIN: self._select_weighted_rr,
            LoadBalanceStrategy.LEAST_LOADED: self._select_least_loaded,
            LoadBalanceStrategy.LOWEST_LATENCY: self._select_lowest_latency,
            LoadBalanceStrategy.RATE_LIMIT_AWARE: self._select_rate_limit_aware,
            LoadBalanceStrategy.RANDOM: self._select_random,
        }
        selector = strategy_map.get(self.strategy, self._select_weighted_rr)
        return selector(model, required_capability)

    def _find_candidates(self, model: str, required_capability: str) -> List[Tuple[ProviderRuntime, AccountInstance]]:
        """Find all (provider, account) that can handle the request."""
        candidates = []
        for pname, pruntime in self.providers.items():
            if not pruntime.config.enabled:
                continue

            # Parse model: "kling/kling-v2.6" -> provider="kling", name="kling-v2.6"
            # Bare model like "kling-v2.6" matches across providers
            model_provider, model_name = (model.split("/", 1) + [None])[:2]

            # If the request specifies a provider prefix, only match that provider
            if model_provider and model_name and model_provider != pname:
                continue

            search_name = model_name or model

            # Check if provider supports the model
            model_config = None
            for m in pruntime.config.models:
                if m.name == search_name:
                    model_config = m
                    break

            if not model_config and pruntime.config.default_model:
                # Default model fallback only for bare model names (no provider prefix)
                if not model_name:
                    for m in pruntime.config.models:
                        if m.name == pruntime.config.default_model:
                            model_config = m
                            break

            # Skip if model not found in this provider
            if not model_config:
                continue

            # Check capability
            if required_capability and required_capability not in model_config.capabilities:
                continue

            # Check healthy accounts
            for acct in pruntime.healthy_accounts:
                candidates.append((pruntime, acct))

        return candidates

    def _select_weighted_rr(self, model: str, required_capability: str) -> Optional[Tuple[ProviderRuntime, AccountInstance]]:
        """Weighted round-robin selection."""
        candidates = self._find_candidates(model, required_capability)
        if not candidates:
            return None

        # Build weighted list
        weighted = []
        for pr, acct in candidates:
            weighted.extend([(pr, acct)] * acct.account.weight)

        if not weighted:
            return None

        idx = self._rr_index["global"] % len(weighted)
        self._rr_index["global"] += 1
        return weighted[idx]

    def _select_least_loaded(self, model: str, required_capability: str) -> Optional[Tuple[ProviderRuntime, AccountInstance]]:
        """Select account with fewest active tasks."""
        candidates = self._find_candidates(model, required_capability)
        if not candidates:
            return None
        return min(candidates, key=lambda x: x[1].active_tasks)

    def _select_lowest_latency(self, model: str, required_capability: str) -> Optional[Tuple[ProviderRuntime, AccountInstance]]:
        """Select account with lowest average latency."""
        candidates = self._find_candidates(model, required_capability)
        if not candidates:
            return None
        # Filter to accounts with latency data, fall back to any
        with_latency = [(p, a) for p, a in candidates if a.avg_latency_ms is not None]
        if with_latency:
            return min(with_latency, key=lambda x: x[1].avg_latency_ms)
        # Fall back to random if no latency data
        return random.choice(candidates)

    def _select_rate_limit_aware(self, model: str, required_capability: str) -> Optional[Tuple[ProviderRuntime, AccountInstance]]:
        """Select account with best available quota."""
        candidates = self._find_candidates(model, required_capability)
        if not candidates:
            return None

        def score(item):
            pr, acct = item
            rpm_rem, daily_rem = acct.available_quota
            # Higher score = better
            w = acct.account.weight
            return (rpm_rem * 10 + daily_rem) * w

        return max(candidates, key=score)

    def _select_random(self, model: str, required_capability: str) -> Optional[Tuple[ProviderRuntime, AccountInstance]]:
        """Random selection."""
        candidates = self._find_candidates(model, required_capability)
        if not candidates:
            return None
        return random.choice(candidates)

    def get_model_list(self) -> List[dict]:
        """Get list of all available models with health info."""
        models = []
        total_accounts = 0
        healthy_accounts = 0

        for pname, pruntime in self.providers.items():
            for acct_instance in pruntime.accounts.values():
                total_accounts += 1
                if acct_instance.is_healthy:
                    healthy_accounts += 1

            for model_cfg in pruntime.config.models:
                healthy = len(pruntime.healthy_accounts)
                models.append({
                    "id": f"{pname}/{model_cfg.name}",
                    "provider": pname,
                    "name": model_cfg.name,
                    "capabilities": model_cfg.capabilities,
                    "max_duration": model_cfg.max_duration,
                    "aspect_ratios": model_cfg.aspect_ratios,
                    "accounts_available": len(pruntime.accounts),
                    "accounts_healthy": healthy,
                })

        return models, total_accounts, healthy_accounts

    def get_account_health(self) -> List[dict]:
        """Get health info for all accounts."""
        result = []
        for pname, pruntime in self.providers.items():
            for acct_instance in pruntime.accounts.values():
                acct = acct_instance.account
                rpm_rem, daily_rem = acct_instance.available_quota
                result.append({
                    "account_id": acct.id,
                    "provider": pname,
                    "enabled": acct.enabled,
                    "healthy": acct_instance.is_healthy,
                    "current_rpm": acct_instance.current_minute_requests,
                    "rpm_limit": acct.rate_limit.rpm,
                    "current_daily": acct_instance.current_day_requests,
                    "daily_limit": acct.rate_limit.daily,
                    "circuit_breaker_state": acct_instance.circuit_breaker.state.value,
                    "avg_latency_ms": acct_instance.avg_latency_ms,
                    "active_tasks": acct_instance.active_tasks,
                })
        return result
