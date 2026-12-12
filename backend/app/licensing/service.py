from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Plan, Subscription, User


class LicensingError(Exception):
    def __init__(
        self, code: str, message: str, *, details: dict[str, int] | None = None
    ) -> None:
        super().__init__(message)
        self.code = code
        self.details = details if details is not None else {}


@dataclass(frozen=True, slots=True)
class ActiveSubscription:
    subscription: Subscription
    plan: Plan


async def lock_user(db: AsyncSession, user_id: UUID) -> User | None:
    """Lock the user row until the caller commits or rolls back."""
    return await db.scalar(
        select(User)
        .where(User.id == user_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def require_active_subscription(
    db: AsyncSession, user: User, *, now: datetime | None = None
) -> ActiveSubscription:
    """Check the open subscription and its plan for an authenticated user."""
    if user.status == "locked":
        raise LicensingError("ACCOUNT_LOCKED", "The account is locked.")

    row = (
        await db.execute(
            select(Subscription, Plan)
            .join(Plan, Plan.id == Subscription.plan_id)
            .where(Subscription.user_id == user.id, Subscription.ended_at.is_(None))
            .execution_options(populate_existing=True)
        )
    ).one_or_none()
    if row is None:
        raise LicensingError("SUBSCRIPTION_INACTIVE", "No active subscription.")

    subscription, plan = row
    checked_at = now if now is not None else datetime.now(UTC)
    if checked_at >= subscription.expires_at:
        raise LicensingError("SUBSCRIPTION_EXPIRED", "The subscription has expired.")
    if checked_at < subscription.starts_at or not plan.is_active:
        raise LicensingError("SUBSCRIPTION_INACTIVE", "No active subscription.")
    return ActiveSubscription(subscription=subscription, plan=plan)
