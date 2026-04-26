import os
from pathlib import Path
from typing import Any, Dict, List, Optional

import yaml
from pydantic import BaseModel, Field
from pydantic_settings import BaseSettings


class RateLimitConfig(BaseModel):
    rpm: int = 20
    tpm: int = 100000
    daily: int = 1000


class CircuitBreakerConfig(BaseModel):
    failure_threshold: int = 5
    recovery_timeout: int = 30
    half_open_max_requests: int = 3


class AccountConfig(BaseModel):
    id: str
    api_key: str = ""
    api_secret: str = ""
    base_url: str = ""
    enabled: bool = True
    weight: int = 10
    rate_limit: RateLimitConfig = RateLimitConfig()


class ModelMapping(BaseModel):
    name: str
    capabilities: List[str] = ["text-to-video"]
    max_duration: int = 60
    aspect_ratios: List[str] = ["16:9", "9:16", "1:1"]


class ProviderConfig(BaseModel):
    name: str
    enabled: bool = True
    description: str = ""
    default_model: str = ""
    models: List[ModelMapping] = []
    accounts: List[AccountConfig] = []


class GatewayConfig(BaseModel):
    host: str = "0.0.0.0"
    port: int = 8000
    api_key: str = ""
    debug: bool = False
    log_level: str = "INFO"


class DatabaseConfig(BaseModel):
    url: str = "sqlite+aiosqlite:///./data/gateway.db"
    echo: bool = False


class MediaConfig(BaseModel):
    storage_path: str = "./data/media"
    base_url: str = "http://localhost:8000/media"
    cleanup_days: int = 7


class WebhookConfig(BaseModel):
    retry_max: int = 3
    retry_delay: int = 5


class PollerConfig(BaseModel):
    interval_seconds: int = 10
    max_concurrent: int = 50


class AppConfig(BaseModel):
    gateway: GatewayConfig = GatewayConfig()
    database: DatabaseConfig = DatabaseConfig()
    media: MediaConfig = MediaConfig()
    webhook: WebhookConfig = WebhookConfig()
    poller: PollerConfig = PollerConfig()
    circuit_breaker: CircuitBreakerConfig = CircuitBreakerConfig()
    providers: List[ProviderConfig] = []
    load_balance_strategy: str = "weighted_round_robin"

    @classmethod
    def load(cls, path: str = "config.yaml") -> "AppConfig":
        """Load configuration from YAML file with env var substitution."""
        config_path = Path(path)
        if not config_path.exists():
            return cls()

        with open(config_path, encoding="utf-8") as f:
            raw = f.read()

        # Environment variable substitution
        raw = os.path.expandvars(raw)
        data = yaml.safe_load(raw)
        return cls(**data)


settings = AppConfig.load()
