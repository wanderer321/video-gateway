import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from app.models.schemas import GenerateRequest
from app.providers.base import ProviderRegistry
from app.providers.factory import create_provider_for_account
from app.scheduler.engine import scheduler
from app.services.settings_manager import settings_manager

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/settings")


@router.get("")
async def get_settings():
    """Get all settings (providers, gateway config, etc.)."""
    return settings_manager.get_all_settings()


@router.get("/providers")
async def list_providers():
    """List all configured providers with their settings."""
    return settings_manager.get_all_settings().get("providers", [])


@router.get("/providers/{name}")
async def get_provider(name: str):
    """Get settings for a specific provider."""
    provider = settings_manager.get_provider(name)
    if provider:
        return provider
    raise HTTPException(status_code=404, detail=f"Provider '{name}' not found")


@router.put("/providers/{name}")
async def update_provider(name: str, config: Dict[str, Any]):
    """Update provider configuration (API keys, etc.)."""
    result = settings_manager.update_provider(name, config)

    # Reinitialize scheduler to pick up new config
    scheduler.initialize()

    return {"status": "ok", "provider": name, "config": result}


@router.delete("/providers/{name}")
async def delete_provider(name: str):
    """Reset provider settings to defaults from config.yaml."""
    success = settings_manager.delete_provider(name)
    if not success:
        raise HTTPException(status_code=404, detail=f"Provider '{name}' not found")
    return {"status": "ok", "message": f"Provider '{name}' settings reset to defaults"}


@router.post("/test")
async def test_connection(body: Dict[str, Any]):
    """Test a provider connection by making a small API call."""
    provider_name = body.get("provider", "")
    api_key = body.get("api_key", "")
    api_secret = body.get("api_secret", "")
    base_url = body.get("base_url", "")
    model = body.get("model", "")

    if not provider_name:
        raise HTTPException(status_code=400, detail="provider is required")
    if not api_key:
        raise HTTPException(status_code=400, detail="api_key is required")

    from app.config import AccountConfig

    account = AccountConfig(
        id=f"{provider_name}-test",
        api_key=api_key,
        api_secret=api_secret,
        base_url=base_url,
        enabled=True,
        weight=1,
    )

    provider = ProviderRegistry.create(provider_name, account)
    if not provider:
        raise HTTPException(status_code=400, detail=f"Unknown provider: {provider_name}")

    try:
        import asyncio
        task_id, response = await asyncio.wait_for(
            provider.submit_task({
                "model": model or "test",
                "prompt": "test connection",
                "duration": 3,
            }),
            timeout=15.0,
        )
        return {
            "status": "ok",
            "message": f"Connection to {provider_name} successful",
            "task_id": task_id,
        }
    except Exception as e:
        logger.warning(f"Connection test failed for {provider_name}: {e}")
        return {
            "status": "error",
            "message": f"Connection failed: {str(e)[:200]}",
        }, 200  # Return 200 so the frontend can read the error


@router.get("/models")
async def get_available_models():
    """Get all available models grouped by provider."""
    result = scheduler.get_models()
    return result
