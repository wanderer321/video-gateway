from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, Field

from app.models.enums import TaskStatus, TaskType


# ========== Request Schemas ==========

class GenerateRequest(BaseModel):
    """Unified generation request."""
    model: str = Field(..., description="Model name (e.g., kling-v2.6, ray-2)")
    prompt: str = Field(..., description="Text prompt for generation")
    task_type: TaskType = Field(default=TaskType.TEXT_TO_VIDEO, description="Type of generation task")
    aspect_ratio: str = Field(default="16:9", description="Aspect ratio (16:9, 9:16, 1:1)")
    duration: int = Field(default=5, ge=1, le=120, description="Duration in seconds")
    image_url: Optional[str] = Field(default=None, description="Input image URL for image-to-video/image-to-image")
    negative_prompt: Optional[str] = Field(default=None, description="Negative prompt")
    fps: Optional[int] = Field(default=None, description="Frames per second")
    resolution: Optional[str] = Field(default=None, description="Output resolution (e.g., 1080p, 4K)")
    seed: Optional[int] = Field(default=None, description="Random seed for reproducibility")
    webhook_url: Optional[str] = Field(default=None, description="URL to call on completion")
    extra_params: Dict[str, Any] = Field(default_factory=dict, description="Provider-specific parameters")


class CancelRequest(BaseModel):
    """Request to cancel a task."""
    reason: str = Field(default="user_cancelled", description="Cancellation reason")


# ========== Response Schemas ==========

class TaskResponse(BaseModel):
    """Task information returned to the client."""
    id: str
    provider: str = ""
    model: str = ""
    request_type: str = ""
    request: Dict[str, Any] = {}
    status: TaskStatus
    progress: int = 0
    error_message: str = ""
    media_urls: List[str] = []
    result_metadata: Dict[str, Any] = {}
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    started_at: Optional[str] = None
    completed_at: Optional[str] = None
    duration_ms: Optional[int] = None


class GenerateResponse(BaseModel):
    """Response after submitting a generation task."""
    id: str
    status: TaskStatus = TaskStatus.PENDING
    message: str = "Task submitted successfully"
    task: TaskResponse


class ModelInfo(BaseModel):
    """Model information."""
    id: str  # Full qualified: provider/model_name
    provider: str
    name: str
    capabilities: List[str] = []
    max_duration: int = 60
    aspect_ratios: List[str] = ["16:9"]
    accounts_available: int = 0
    accounts_healthy: int = 0
    estimated_queue_time: Optional[int] = None  # seconds


class AccountHealth(BaseModel):
    """Account health and quota info."""
    account_id: str
    provider: str
    enabled: bool
    healthy: bool
    current_rpm: int = 0
    rpm_limit: int = 20
    current_daily: int = 0
    daily_limit: int = 1000
    circuit_breaker_state: str = "closed"
    avg_latency_ms: Optional[int] = None


class ModelsResponse(BaseModel):
    """Response listing all available models."""
    models: List[ModelInfo] = []
    total_accounts: int = 0
    healthy_accounts: int = 0


class ErrorResponse(BaseModel):
    """Error response."""
    error: str
    detail: Optional[str] = None
    code: str = "internal_error"
