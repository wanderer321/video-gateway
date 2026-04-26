import logging
from typing import Optional

from fastapi import APIRouter, HTTPException, Query, Request

from app.models.enums import TaskStatus
from app.models.schemas import (
    CancelRequest,
    ErrorResponse,
    GenerateRequest,
    GenerateResponse,
    ModelsResponse,
    TaskResponse,
)
from app.scheduler.engine import scheduler
from app.services.task_manager import task_manager

logger = logging.getLogger(__name__)

router = APIRouter()


@router.get("/health")
async def health():
    """Health check endpoint."""
    return {"status": "ok", "service": "video-gateway"}


@router.post("/v1/generate", response_model=GenerateResponse)
async def generate(request: GenerateRequest, http_request: Request):
    """Submit a generation task.

    Accepts unified parameters and routes to the best provider/account.
    """
    try:
        client_ip = http_request.client.host if http_request.client else "unknown"
        task = await task_manager.create_task(request, client_ip)
        return GenerateResponse(
            id=task.id,
            status=task.status,
            message="Task submitted successfully",
            task=task,
        )
    except ValueError as e:
        raise HTTPException(status_code=503, detail=str(e))
    except Exception as e:
        logger.exception("Generation failed")
        raise HTTPException(status_code=500, detail=f"Internal error: {str(e)[:200]}")


@router.get("/v1/tasks/{task_id}", response_model=TaskResponse)
async def get_task(task_id: str):
    """Get task status and results."""
    task = await task_manager.get_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return task


@router.get("/v1/tasks", response_model=dict)
async def list_tasks(
    status: Optional[str] = Query(None, description="Filter by status"),
    provider: Optional[str] = Query(None, description="Filter by provider"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """List tasks with optional filters."""
    tasks, total = await task_manager.list_tasks(
        status=status,
        provider=provider,
        limit=limit,
        offset=offset,
    )
    return {
        "tasks": [TaskResponse(**t.model_dump()) if isinstance(t, TaskResponse) else t for t in tasks],
        "total": total,
        "limit": limit,
        "offset": offset,
    }


@router.delete("/v1/tasks/{task_id}")
async def cancel_task(task_id: str):
    """Cancel a running/pending task."""
    cancelled = await task_manager.cancel_task(task_id)
    if not cancelled:
        task = await task_manager.get_task(task_id)
        if not task:
            raise HTTPException(status_code=404, detail="Task not found")
        return {
            "task_id": task_id,
            "status": task.status.value,
            "message": f"Cannot cancel task in '{task.status.value}' state",
        }
    return {"task_id": task_id, "status": "cancelled", "message": "Task cancelled"}


@router.get("/v1/models", response_model=ModelsResponse)
async def list_models():
    """List all available models with account health info."""
    result = scheduler.get_models()
    return ModelsResponse(
        models=result["models"],
        total_accounts=result["total_accounts"],
        healthy_accounts=result["healthy_accounts"],
    )


@router.get("/v1/accounts/health")
async def account_health():
    """Get health status for all configured accounts."""
    return {"accounts": scheduler.get_account_health()}


@router.get("/metrics")
async def metrics():
    """Prometheus-style metrics endpoint."""
    health_data = scheduler.get_account_health()
    lines = ["# HELP video_gateway_account_health Account health status", '# TYPE video_gateway_account_health gauge']
    for h in health_data:
        lines.append(f'video_gateway_account_health{{provider="{h["provider"]}",account="{h["account_id"]}"}} {1 if h["healthy"] else 0}')

    lines.append("")
    lines.append("# HELP video_gateway_circuit_breaker Circuit breaker state")
    lines.append('# TYPE video_gateway_circuit_breaker gauge')
    state_map = {"closed": 0, "half_open": 1, "open": 2}
    for h in health_data:
        state_val = state_map.get(h["circuit_breaker_state"], 0)
        lines.append(f'video_gateway_circuit_breaker{{provider="{h["provider"]}",account="{h["account_id"]}"}} {state_val}')

    return "\n".join(lines)
