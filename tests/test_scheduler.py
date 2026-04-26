"""Tests for scheduler engine, load balancer, and circuit breaker."""

import time
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models.enums import CircuitBreakerState, LoadBalanceStrategy, TaskStatus
from app.scheduler.circuit_breaker import CircuitBreaker
from app.scheduler.load_balancer import AccountInstance, LoadBalancer, ProviderRuntime
from app.config import AccountConfig, ProviderConfig


class TestCircuitBreaker:
    """Circuit breaker state machine tests."""

    def test_initial_state(self):
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=1)
        assert cb.state == CircuitBreakerState.CLOSED
        assert cb.allow_request() is True

    def test_open_after_failures(self):
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=60)
        for _ in range(3):
            cb.record_failure()
        assert cb.state == CircuitBreakerState.OPEN
        assert cb.allow_request() is False

    def test_recovery_from_open_to_half_open(self):
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.1)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitBreakerState.OPEN
        assert cb.allow_request() is False

        # Wait for timeout
        time.sleep(0.15)
        assert cb.state == CircuitBreakerState.HALF_OPEN
        assert cb.allow_request() is True

    def test_half_open_success_resets(self):
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.1)
        cb.record_failure()
        cb.record_failure()
        assert cb.state == CircuitBreakerState.OPEN

        time.sleep(0.15)
        assert cb.state == CircuitBreakerState.HALF_OPEN
        assert cb.allow_request() is True

        # Success should reset to CLOSED
        cb.record_success()
        cb.record_success()
        cb.record_success()
        assert cb.state == CircuitBreakerState.CLOSED

    def test_half_open_failure_reopens(self):
        cb = CircuitBreaker(failure_threshold=2, recovery_timeout=0.1)
        cb.record_failure()
        cb.record_failure()

        time.sleep(0.15)
        assert cb.state == CircuitBreakerState.HALF_OPEN
        assert cb.allow_request() is True

        # Failure in half-open should go back to OPEN
        cb.record_failure()
        assert cb.state == CircuitBreakerState.OPEN

    def test_reset(self):
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=60)
        for _ in range(3):
            cb.record_failure()
        assert cb.state == CircuitBreakerState.OPEN

        cb.reset()
        assert cb.state == CircuitBreakerState.CLOSED
        assert cb.allow_request() is True

    def test_success_in_closed_resets_failure_count(self):
        cb = CircuitBreaker(failure_threshold=3, recovery_timeout=60)
        cb.record_failure()
        cb.record_failure()
        cb.record_success()
        # Should not open because failure count is reset
        cb.record_failure()
        assert cb.state == CircuitBreakerState.CLOSED

    def test_half_open_limits_requests(self):
        cb = CircuitBreaker(failure_threshold=1, recovery_timeout=0.1, half_open_max_requests=2)
        cb.record_failure()

        time.sleep(0.15)
        assert cb.state == CircuitBreakerState.HALF_OPEN

        # Should allow up to 2 requests
        assert cb.allow_request() is True
        assert cb.allow_request() is True
        assert cb.allow_request() is False  # Third should be blocked


class TestLoadBalancer:
    """Load balancer selection strategy tests."""

    @pytest.fixture
    def lb_with_providers(self) -> LoadBalancer:
        lb = LoadBalancer(strategy=LoadBalanceStrategy.WEIGHTED_ROUND_ROBIN)
        lb.add_provider(ProviderConfig(
            name="provider-a",
            enabled=True,
            default_model="model-v1",
            models=[{"name": "model-v1", "capabilities": ["text-to-video"]}],
            accounts=[
                AccountConfig(id="a-1", api_key="key-1", weight=10, enabled=True),
                AccountConfig(id="a-2", api_key="key-2", weight=5, enabled=True),
            ],
        ))
        lb.add_provider(ProviderConfig(
            name="provider-b",
            enabled=True,
            default_model="model-v2",
            models=[{"name": "model-v2", "capabilities": ["text-to-video"]}],
            accounts=[
                AccountConfig(id="b-1", api_key="key-3", weight=8, enabled=True),
            ],
        ))
        return lb

    def test_weighted_round_robin(self, lb_with_providers):
        lb = lb_with_providers
        result = lb.select("model-v1", "text-to-video")
        assert result is not None
        pr, acct = result
        assert pr.config.name in ("provider-a", "provider-b")

    def test_least_loaded(self, lb_with_providers):
        lb = lb_with_providers
        lb.strategy = LoadBalanceStrategy.LEAST_LOADED
        result = lb.select("model-v1", "text-to-video")
        assert result is not None

    def test_random(self, lb_with_providers):
        lb = lb_with_providers
        lb.strategy = LoadBalanceStrategy.RANDOM
        result = lb.select("model-v1", "text-to-video")
        assert result is not None

    def test_select_no_candidates(self):
        lb = LoadBalancer()
        result = lb.select("nonexistent-model", "text-to-video")
        assert result is None

    def test_healthy_accounts_only(self, lb_with_providers):
        lb = lb_with_providers
        # Make all accounts unhealthy via circuit breaker
        for pr in lb.providers.values():
            for acct in pr.accounts.values():
                acct.circuit_breaker.record_failure()
                acct.circuit_breaker.record_failure()
                acct.circuit_breaker.record_failure()
                acct.circuit_breaker.record_failure()
                acct.circuit_breaker.record_failure()

        result = lb.select("model-v1", "text-to-video")
        assert result is None  # No healthy accounts

    def test_disabled_provider(self, lb_with_providers):
        lb = lb_with_providers
        lb.providers["provider-a"].config.enabled = False
        result = lb.select("model-v1", "text-to-video")
        # Should still find provider-b's model-v1 through fallback to default model
        assert result is not None

    def test_rate_limit_tracking(self, lb_with_providers):
        lb = lb_with_providers
        result = lb.select("model-v1", "text-to-video")
        assert result is not None
        pr, acct = result

        # Record a request
        acct.record_request()
        rpm_rem, daily_rem = acct.available_quota
        assert rpm_rem < acct.account.rate_limit.rpm

    def test_model_not_found(self, lb_with_providers):
        lb = lb_with_providers
        result = lb.select("unknown-model", "text-to-video")
        assert result is not None  # Falls back to default model


class TestAccountInstance:
    """AccountInstance runtime wrapper tests."""

    def test_initial_state(self, sample_account):
        acct = AccountInstance(sample_account, "test-provider")
        assert acct.active_tasks == 0
        assert acct.total_tasks == 0
        assert acct.failed_tasks == 0
        assert acct.is_healthy is True

    def test_record_request(self, sample_account):
        acct = AccountInstance(sample_account, "test")
        acct.record_request()
        assert acct.active_tasks == 1
        assert acct.total_tasks == 1

    def test_record_completion_success(self, sample_account):
        acct = AccountInstance(sample_account, "test")
        acct.record_request()
        acct.record_completion(latency_ms=100, success=True)
        assert acct.active_tasks == 0
        assert acct.avg_latency_ms == 100

    def test_record_completion_failure(self, sample_account):
        acct = AccountInstance(sample_account, "test")
        for _ in range(5):
            acct.record_request()
            acct.record_completion(success=False)
        assert acct.is_healthy is False  # Circuit breaker opened

    def test_latency_tracking(self, sample_account):
        acct = AccountInstance(sample_account, "test")
        for lat in [100, 200, 150]:
            acct.record_request()
            acct.record_completion(latency_ms=lat, success=True)
        assert acct.avg_latency_ms == 150  # Average of 100, 200, 150

    def test_available_quota(self, sample_account):
        acct = AccountInstance(sample_account, "test")
        rpm_rem, daily_rem = acct.available_quota
        assert rpm_rem == sample_account.rate_limit.rpm
        assert daily_rem == sample_account.rate_limit.daily

        acct.record_request()
        rpm_rem2, daily_rem2 = acct.available_quota
        assert rpm_rem2 == rpm_rem - 1
        assert daily_rem2 == daily_rem - 1

    def test_disabled_account(self):
        acct_config = AccountConfig(id="disabled", api_key="key", enabled=False)
        acct = AccountInstance(acct_config, "test")
        assert acct.is_healthy is False
