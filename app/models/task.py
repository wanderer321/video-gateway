import json
from datetime import datetime

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.database import Base


class TaskModel(Base):
    __tablename__ = "tasks"

    id: Mapped[str] = mapped_column(String(64), primary_key=True)
    # Provider info
    provider: Mapped[str] = mapped_column(String(64), index=True, default="")
    account_id: Mapped[str] = mapped_column(String(64), default="")
    model: Mapped[str] = mapped_column(String(128), default="")
    original_task_id: Mapped[str] = mapped_column(String(256), default="", index=True)

    # Request
    request_type: Mapped[str] = mapped_column(String(32), default="text-to-video")
    request_data: Mapped[str] = mapped_column(Text, default="{}")  # JSON string

    # Status
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    progress: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str] = mapped_column(Text, default="")

    # Result
    media_urls: Mapped[str] = mapped_column(Text, default="[]")  # JSON array
    local_paths: Mapped[str] = mapped_column(Text, default="[]")
    result_metadata: Mapped[str] = mapped_column(Text, default="{}")

    # Webhook
    webhook_url: Mapped[str] = mapped_column(String(512), default="")
    webhook_retries: Mapped[int] = mapped_column(Integer, default=0)
    webhook_delivered: Mapped[bool] = mapped_column(Boolean, default=False)

    # Timing
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), onupdate=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # Caller info
    client_ip: Mapped[str] = mapped_column(String(64), default="")
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    parent_task_id: Mapped[str] = mapped_column(String(64), default="")

    @property
    def request(self) -> dict:
        return json.loads(self.request_data)

    @request.setter
    def request(self, value: dict):
        self.request_data = json.dumps(value, ensure_ascii=False)

    @property
    def media_urls_list(self) -> list:
        return json.loads(self.media_urls)

    @media_urls_list.setter
    def media_urls_list(self, value: list):
        self.media_urls = json.dumps(value)

    @property
    def local_paths_list(self) -> list:
        return json.loads(self.local_paths)

    @local_paths_list.setter
    def local_paths_list(self, value: list):
        self.local_paths = json.dumps(value)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "provider": self.provider,
            "account_id": self.account_id,
            "model": self.model,
            "request_type": self.request_type,
            "request": self.request,
            "status": self.status,
            "progress": self.progress,
            "error_message": self.error_message,
            "media_urls": self.media_urls_list,
            "result_metadata": json.loads(self.result_metadata),
            "webhook_url": self.webhook_url,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "updated_at": self.updated_at.isoformat() if self.updated_at else None,
            "started_at": self.started_at.isoformat() if self.started_at else None,
            "completed_at": self.completed_at.isoformat() if self.completed_at else None,
            "duration_ms": self.duration_ms,
        }
