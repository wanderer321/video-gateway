from enum import Enum


class TaskStatus(str, Enum):
    """Unified task status across all providers."""
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class TaskType(str, Enum):
    TEXT_TO_VIDEO = "text-to-video"
    IMAGE_TO_VIDEO = "image-to-video"
    VIDEO_TO_VIDEO = "video-to-video"
    TEXT_TO_IMAGE = "text-to-image"
    IMAGE_TO_IMAGE = "image-to-image"
    VIDEO_EDIT = "video-edit"


class CircuitBreakerState(str, Enum):
    CLOSED = "closed"          # Normal operation
    OPEN = "open"              # Failing, requests rejected
    HALF_OPEN = "half_open"    # Testing recovery


class LoadBalanceStrategy(str, Enum):
    WEIGHTED_ROUND_ROBIN = "weighted_round_robin"
    LEAST_LOADED = "least_loaded"
    LOWEST_LATENCY = "lowest_latency"
    RATE_LIMIT_AWARE = "rate_limit_aware"
    RANDOM = "random"
