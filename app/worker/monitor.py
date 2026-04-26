import asyncio
import logging
import time

from app.scheduler.engine import scheduler

logger = logging.getLogger(__name__)


class HealthMonitor:
    """Background worker that periodically checks provider account health.

    Monitors:
    - Circuit breaker states
    - Rate limit counters (reset per-minute counters)
    """

    def __init__(self, interval_seconds: int = 60):
        self.interval_seconds = interval_seconds
        self._running = False

    async def start(self):
        """Start the monitoring loop."""
        self._running = True
        logger.info(f"Health monitor started (interval={self.interval_seconds}s)")

        while self._running:
            try:
                self._reset_rate_limits()
                self._log_health_summary()
            except Exception as e:
                logger.exception(f"Monitor cycle error: {e}")

            await asyncio.sleep(self.interval_seconds)

    async def stop(self):
        self._running = False
        logger.info("Health monitor stopped")

    def _reset_rate_limits(self):
        """Reset per-minute rate limit counters."""
        for pname, pruntime in scheduler.load_balancer.providers.items():
            for acct_instance in pruntime.accounts.values():
                acct_instance.current_minute_requests = 0

    def _log_health_summary(self):
        """Log a summary of all provider/account health."""
        health_data = scheduler.get_account_health()
        if not health_data:
            return

        total = len(health_data)
        healthy = sum(1 for h in health_data if h["healthy"])
        open_circuits = sum(1 for h in health_data if h["circuit_breaker_state"] == "open")

        logger.info(
            f"Health summary: {healthy}/{total} healthy, "
            f"{open_circuits} circuits open"
        )

        # Log details for unhealthy accounts
        for h in health_data:
            if not h["healthy"]:
                logger.warning(
                    f"Unhealthy account: {h['provider']}/{h['account_id']} "
                    f"(circuit={h['circuit_breaker_state']}, "
                    f"daily={h['current_daily']}/{h['daily_limit']})"
                )


# Global singleton
health_monitor = HealthMonitor()
