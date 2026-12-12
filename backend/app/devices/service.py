from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit.service import log_activity
from app.auth.security import make_hwid_digest
from app.db.models import Device, Session, User
from app.licensing.service import (
    ActiveSubscription,
    LicensingError,
    lock_user,
    require_active_subscription,
)


@dataclass(frozen=True, slots=True)
class DeviceRegistration:
    user: User
    device: Device
    license: ActiveSubscription


async def register_device(
    db: AsyncSession, *, user_id: UUID, hwid: str, label: str
) -> DeviceRegistration:
    """Register a device for an authenticated user within the caller's transaction."""
    user = await lock_user(db, user_id)
    if user is None:
        raise LicensingError(
            "INVALID_CREDENTIALS", "The account could not be verified."
        )

    active_license = await require_active_subscription(db, user)
    hwid_digest = make_hwid_digest(user_id, hwid)
    devices = (
        await db.scalars(
            select(Device)
            .where(Device.user_id == user.id, Device.revoked_at.is_(None))
            .order_by(Device.created_at, Device.id)
            .execution_options(populate_existing=True)
        )
    ).all()
    now = datetime.now(UTC)
    for device in devices:
        if device.hwid_digest == hwid_digest:
            device.label = label
            device.last_seen_at = now
            return DeviceRegistration(user, device, active_license)

    plan = active_license.plan
    slots_needed = len(devices) - plan.max_devices + 1
    if slots_needed > 0:
        if plan.device_limit_policy == "reject_new":
            raise LicensingError(
                "DEVICE_LIMIT_REACHED",
                "The account has reached its device limit.",
                details={
                    "max_devices": plan.max_devices,
                    "registered_devices": len(devices),
                },
            )

        replaced_devices = devices[:slots_needed]
        for device in replaced_devices:
            device.revoked_at = now
            log_activity(
                db,
                event_type="device.replaced",
                result="success",
                actor_user_id=user.id,
                subject_user_id=user.id,
                device_id=device.id,
                reason_code="DEVICE_REVOKED",
            )
        await db.execute(
            update(Session)
            .where(
                Session.device_id.in_([device.id for device in replaced_devices]),
                Session.revoked_at.is_(None),
            )
            .values(revoked_at=now, revoked_reason="DEVICE_REVOKED")
        )

    new_device = Device(
        user_id=user.id, hwid_digest=hwid_digest, label=label, last_seen_at=now
    )
    db.add(new_device)
    await db.flush()
    return DeviceRegistration(user, new_device, active_license)
