import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import settings as global_settings

logger = logging.getLogger(__name__)

SETTINGS_FILE = Path("data/settings.json")


class SettingsManager:
    """Runtime settings manager for provider configurations.

    Stores API keys and provider settings in a JSON file.
    These override config.yaml values at runtime.
    """

    def __init__(self):
        self._data: Dict[str, Any] = {"providers": {}}
        self._load()

    def _load(self):
        if SETTINGS_FILE.exists():
            try:
                with open(SETTINGS_FILE, encoding="utf-8") as f:
                    content = f.read().strip()
                    if content:
                        self._data = json.loads(content)
                logger.info(f"Settings loaded from {SETTINGS_FILE}")
            except (json.JSONDecodeError, IOError) as e:
                logger.warning(f"Failed to load settings: {e}")

    def _save(self):
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
            json.dump(self._data, f, indent=2, ensure_ascii=False)

    def get_providers(self) -> Dict[str, Any]:
        """Get all provider settings."""
        return self._data.get("providers", {})

    def get_provider(self, name: str) -> Optional[Dict[str, Any]]:
        """Get settings for a specific provider."""
        return self._data.get("providers", {}).get(name)

    def update_provider(self, name: str, config: Dict[str, Any]) -> Dict[str, Any]:
        """Update or create provider settings."""
        if "providers" not in self._data:
            self._data["providers"] = {}
        self._data["providers"][name] = config
        self._save()
        logger.info(f"Updated provider settings: {name}")
        return self._data["providers"][name]

    def delete_provider(self, name: str) -> bool:
        """Delete provider settings."""
        if name in self._data.get("providers", {}):
            del self._data["providers"][name]
            self._save()
            return True
        return False

    def get_all_settings(self) -> Dict[str, Any]:
        """Get full settings including metadata."""
        providers = self._data.get("providers", {})

        # Merge with config.yaml provider info
        merged = []
        for pcfg in global_settings.providers:
            runtime = providers.get(pcfg.name, {})
            merged.append({
                "name": pcfg.name,
                "description": pcfg.description,
                "enabled": runtime.get("enabled", pcfg.enabled),
                "models": [{"name": m.name, "capabilities": m.capabilities} for m in pcfg.models],
                "default_model": pcfg.default_model,
                "accounts": runtime.get("accounts", [
                    {
                        "id": a.id,
                        "api_key": self._mask_key(a.api_key),
                        "api_secret": self._mask_key(a.api_secret) if a.api_secret else "",
                        "base_url": a.base_url,
                        "enabled": a.enabled,
                        "weight": a.weight,
                        "rate_limit": {
                            "rpm": a.rate_limit.rpm,
                            "daily": a.rate_limit.daily,
                        },
                    }
                    for a in pcfg.accounts
                ]),
                "has_runtime_overrides": pcfg.name in providers,
            })

        return {
            "providers": merged,
            "gateway": {
                "host": global_settings.gateway.host,
                "port": global_settings.gateway.port,
                "debug": global_settings.gateway.debug,
                "log_level": global_settings.gateway.log_level,
            },
            "load_balance_strategy": global_settings.load_balance_strategy,
        }

    def _mask_key(self, key: str) -> str:
        """Mask an API key for display."""
        if not key or len(key) < 8:
            return key
        return key[:4] + "****" + key[-4:]

    def save_environment(self, env_vars: Dict[str, str]) -> Dict[str, Any]:
        """Save environment variable overrides."""
        if "env" not in self._data:
            self._data["env"] = {}
        self._data["env"].update(env_vars)
        self._save()

        # Apply to current process environment
        for key, value in env_vars.items():
            os.environ[key] = value

        return self._data["env"]


settings_manager = SettingsManager()
