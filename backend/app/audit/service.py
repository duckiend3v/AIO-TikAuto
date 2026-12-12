from collections.abc import Mapping
from typing import Any, Literal
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import ActivityLog


def log_activity(
    db: AsyncSession,
    *,
    event_type: str,
    result: Literal["success", "failure"],
    actor_user_id: UUID | None = None,
    subject_user_id: UUID | None = None,
    device_id: UUID | None = None,
    session_id: UUID | None = None,
    reason_code: str | None = None,
    metadata: Mapping[str, Any] | None = None,
) -> ActivityLog:
    """Stage an audit event with safe, caller-selected metadata in the current transaction."""
    event = ActivityLog(
        event_type=event_type,
        result=result,
        actor_user_id=actor_user_id,
        subject_user_id=subject_user_id,
        device_id=device_id,
        session_id=session_id,
        reason_code=reason_code,
        event_metadata=dict(metadata) if metadata is not None else {},
    )
    db.add(event)
    return event
