import time
from threading import Lock

from app.config import settings
from app.models.enums import CircuitBreakerState


class CircuitBreaker:
    """Circuit breaker for provider account health management.

    States:
        CLOSED  - Normal operation, requests pass through
        OPEN    - Failure threshold exceeded, requests rejected
        HALF_OPEN - Testing if service has recovered
    """

    def __init__(
        self,
        failure_threshold: int | None = None,
        recovery_timeout: int | None = None,
        half_open_max_requests: int | None = None,
    ):
        cfg = settings.circuit_breaker
        self.failure_threshold = failure_threshold or cfg.failure_threshold
        self.recovery_timeout = recovery_timeout or cfg.recovery_timeout
        self.half_open_max_requests = half_open_max_requests or cfg.half_open_max_requests

        self._state = CircuitBreakerState.CLOSED
        self._failure_count = 0
        self._last_failure_time = 0.0
        self._half_open_requests = 0
        self._success_count = 0
        self._lock = Lock()

    @property
    def state(self) -> CircuitBreakerState:
        self._check_transition()
        return self._state

    def _check_transition(self):
        """Automatically transition from OPEN to HALF_OPEN after timeout."""
        if self._state == CircuitBreakerState.OPEN:
            if time.time() - self._last_failure_time >= self.recovery_timeout:
                self._state = CircuitBreakerState.HALF_OPEN
                self._half_open_requests = 0

    def allow_request(self) -> bool:
        """Check if a request should be allowed through."""
        with self._lock:
            self._check_transition()

            if self._state == CircuitBreakerState.CLOSED:
                return True

            if self._state == CircuitBreakerState.OPEN:
                return False

            # HALF_OPEN: allow limited requests
            if self._half_open_requests < self.half_open_max_requests:
                self._half_open_requests += 1
                return True

            return False

    def record_success(self):
        """Record a successful request."""
        with self._lock:
            if self._state == CircuitBreakerState.HALF_OPEN:
                self._success_count += 1
                if self._success_count >= self.half_open_max_requests:
                    self._state = CircuitBreakerState.CLOSED
                    self._failure_count = 0
                    self._success_count = 0
                    self._half_open_requests = 0
            else:
                self._failure_count = 0

    def record_failure(self):
        """Record a failed request."""
        with self._lock:
            self._failure_count += 1
            self._last_failure_time = time.time()

            if self._state == CircuitBreakerState.HALF_OPEN:
                self._state = CircuitBreakerState.OPEN
                self._success_count = 0
            elif self._failure_count >= self.failure_threshold:
                self._state = CircuitBreakerState.OPEN
                self._success_count = 0

    def reset(self):
        """Manually reset the circuit breaker to CLOSED."""
        with self._lock:
            self._state = CircuitBreakerState.CLOSED
            self._failure_count = 0
            self._last_failure_time = 0.0
            self._half_open_requests = 0
            self._success_count = 0

    def get_metrics(self) -> dict:
        return {
            "state": self._state.value,
            "failure_count": self._failure_count,
            "last_failure_time": self._last_failure_time,
            "success_count": self._success_count,
        }
