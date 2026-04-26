import logging
from typing import Any, Dict, Optional

from app.config import AccountConfig, ProviderConfig, settings
from app.providers.base import BaseProvider, ProviderRegistry

logger = logging.getLogger(__name__)


def create_provider_for_account(provider_name: str, account: Optional[AccountConfig]) -> Optional[BaseProvider]:
    """Create a provider adapter instance for the given provider name and account.

    Looks up the account config from global settings if only provider name is given.
    """
    if account:
        return ProviderRegistry.create(provider_name, account)

    # Find account from config
    for pcfg in settings.providers:
        if pcfg.name == provider_name and pcfg.enabled and pcfg.accounts:
            # Use first enabled account
            for acct in pcfg.accounts:
                if acct.enabled:
                    return ProviderRegistry.create(provider_name, acct)

    logger.warning(f"No enabled account found for provider: {provider_name}")
    return None


def get_all_providers() -> Dict[str, Any]:
    """Get all configured provider adapters."""
    providers = {}
    for pcfg in settings.providers:
        if not pcfg.enabled:
            continue
        for acct in pcfg.accounts:
            if acct.enabled:
                provider = ProviderRegistry.create(pcfg.name, acct)
                if provider:
                    providers[f"{pcfg.name}/{acct.id}"] = provider
    return providers
