"""Models and enums for the core task dispatcher."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum
from typing import Any


class JobStatus(str, Enum):
    QUEUED = "queued"          # Chờ đến lượt chạy
    RUNNING = "running"        # Đang thực thi
    PAUSED = "paused"          # Tạm dừng tại điểm an toàn (vẫn giữ slot worker)
    COMPLETED = "completed"    # Hoàn thành thành công
    STOPPED = "stopped"        # Bị hủy bởi người dùng hoặc kill-switch
    FAILED = "failed"          # Gặp lỗi ngoại lệ trong quá trình chạy
    INTERRUPTED = "interrupted"  # Bị gián đoạn do app tắt đột ngột từ phiên trước


class LogLevel(str, Enum):
    DEBUG = "debug"
    INFO = "info"
    WARNING = "warning"
    ERROR = "error"


@dataclass(slots=True)
class Job:
    """Represents a job record matching the managed SQLite database schema."""
    id: str
    owner_user_id: str
    account_id: str | None
    kind: str
    config_json: str
    status: JobStatus
    progress_json: str = "{}"
    created_at: str = ""
    started_at: str | None = None
    finished_at: str | None = None
    account_uid: str = ""
    account_username: str = ""

    @property
    def progress_percent(self) -> float:
        import json
        try:
            data = json.loads(self.progress_json) if self.progress_json else {}
            return float(data.get("percent", 0.0))
        except (ValueError, TypeError):
            return 0.0


@dataclass(slots=True)
class JobEvent:
    """Represents a logged event/milestone emitted during job execution."""
    id: str
    owner_user_id: str
    job_id: str
    level: LogLevel
    event_code: str
    message: str
    metadata_json: str = "{}"
    created_at: str = ""
    account_uid: str = ""
