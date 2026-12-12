from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Response
from sqlalchemy import Select, func, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.v1.admin.schemas import (
    ActivityResponse,
    AdminErrorResponse,
    AdminIdentity,
    AdminLoginRequest,
    AdminLoginResponse,
    CustomerCreate,
    CustomerPatch,
    CustomerResponse,
    CustomerStatus,
    DeviceResponse,
    Page,
    PlanCreate,
    PlanPatch,
    PlanResponse,
    ResetDeviceRequest,
    ResetDeviceResponse,
    SubscriptionRequest,
    SubscriptionResponse,
)
from app.audit.service import log_activity
from app.auth.dependencies import (
    AdminError,
    AppSettings,
    Database,
    create_admin_access_token,
    get_current_admin_user,
)
from app.auth.security import generate_refresh_token, hash_password, verify_password
from app.db.models import ActivityLog, Device, Plan, Session, Subscription, User
from app.licensing.service import lock_user

router = APIRouter(
    tags=["Admin"],
    responses={
        status: {"model": AdminErrorResponse}
        for status in (401, 403, 404, 409, 422, 503)
    },
)
CurrentAdmin = Annotated[User, Depends(get_current_admin_user)]
PageLimit = Annotated[int, Query(ge=1, le=100)]
_dummy_password_hash = hash_password(generate_refresh_token())


async def _page(db, query: Select, model, cursor: UUID | None, limit: int):
    if cursor is not None:
        timestamp = await db.scalar(select(model.created_at).where(model.id == cursor))
        if timestamp is None:
            raise AdminError(422, "INVALID_CURSOR", "The pagination cursor is invalid.")
        query = query.where(
            tuple_(model.created_at, model.id) < tuple_(timestamp, cursor)
        )
    rows = (
        await db.execute(
            query.order_by(model.created_at.desc(), model.id.desc()).limit(limit + 1)
        )
    ).all()
    return rows[:limit], rows[limit - 1][0].id if len(rows) > limit else None


def _live_sessions():
    return select(Session.id).where(
        Session.revoked_at.is_(None), Session.lease_expires_at > func.now()
    )


def _customer_query():
    return (
        select(
            User,
            Subscription,
            Plan,
            _live_sessions().where(Session.user_id == User.id).exists(),
            select(func.max(Session.last_seen_at))
            .where(Session.user_id == User.id)
            .scalar_subquery(),
        )
        .outerjoin(
            Subscription,
            (Subscription.user_id == User.id) & Subscription.ended_at.is_(None),
        )
        .outerjoin(Plan, Plan.id == Subscription.plan_id)
        .where(User.role == "customer")
    )


def _subscription_response(
    subscription: Subscription, plan: Plan
) -> SubscriptionResponse:
    now = datetime.now(UTC)
    status: Literal["active", "expired", "scheduled", "inactive"] = "active"
    if subscription.expires_at <= now:
        status = "expired"
    elif subscription.starts_at > now:
        status = "scheduled"
    elif not plan.is_active:
        status = "inactive"
    return SubscriptionResponse(
        id=subscription.id,
        plan_code=plan.code,
        starts_at=subscription.starts_at,
        expires_at=subscription.expires_at,
        status=status,
    )


def _customer_response(user, subscription, plan, online, last_seen) -> CustomerResponse:
    return CustomerResponse(
        id=user.id,
        username=user.username,
        email=user.email,
        status=user.status,
        is_online=online,
        last_seen_at=last_seen,
        created_at=user.created_at,
        subscription=_subscription_response(subscription, plan)
        if subscription is not None
        else None,
    )


async def _customer_by_id(db: AsyncSession, user_id: UUID) -> CustomerResponse:
    row = (await db.execute(_customer_query().where(User.id == user_id))).one()
    return _customer_response(*row)


async def _lock_customer(db: AsyncSession, user_id: UUID) -> User:
    user = await lock_user(db, user_id)
    if user is None or user.role != "customer":
        raise AdminError(404, "CUSTOMER_NOT_FOUND", "The customer was not found.")
    return user


async def _active_plan(db: AsyncSession, code: str) -> Plan:
    # Plan locks come before customer locks when an operation needs both.
    plan = await db.scalar(
        select(Plan)
        .where(func.upper(Plan.code) == code)
        .order_by((Plan.code == code).desc(), Plan.id)
        .limit(1)
        .with_for_update()
    )
    if plan is None:
        raise AdminError(404, "PLAN_NOT_FOUND", "The plan was not found.")
    if not plan.is_active:
        raise AdminError(409, "PLAN_INACTIVE", "The plan is inactive.")
    return plan


async def _open_subscription(db: AsyncSession, user_id: UUID) -> Subscription | None:
    return await db.scalar(
        select(Subscription).where(
            Subscription.user_id == user_id, Subscription.ended_at.is_(None)
        )
    )


def _validate_expiry(expires_at: datetime, after: datetime) -> None:
    if expires_at <= after:
        raise AdminError(
            422,
            "INVALID_EXPIRY",
            "The expiry must be in the future and after the start.",
        )


async def _revoke_sessions(
    db: AsyncSession,
    user_id: UUID,
    now: datetime,
    reason: str,
    *,
    device_ids: list[UUID] | None = None,
) -> int:
    statement = update(Session).where(
        Session.user_id == user_id, Session.revoked_at.is_(None)
    )
    if device_ids is not None:
        statement = statement.where(Session.device_id.in_(device_ids))
    ids = await db.scalars(
        statement.values(revoked_at=now, revoked_reason=reason).returning(Session.id)
    )
    return len(ids.all())


async def _enforce_device_limit(
    db: AsyncSession, user_id: UUID, max_devices: int, now: datetime
) -> list[UUID]:
    surplus = (
        await db.scalars(
            select(Device)
            .where(Device.user_id == user_id, Device.revoked_at.is_(None))
            .order_by(Device.created_at.desc(), Device.id.desc())
            .offset(max_devices)
        )
    ).all()
    if not surplus:
        return []
    ids = [device.id for device in surplus]
    for device in surplus:
        device.revoked_at = now
    await _revoke_sessions(db, user_id, now, "DEVICE_REVOKED", device_ids=ids)
    return ids


@router.post("/auth/login")
async def login(
    payload: AdminLoginRequest, db: Database, settings: AppSettings, response: Response
) -> AdminLoginResponse:
    identifier = func.lower(payload.identifier)
    async with db.begin():
        rows = (
            await db.execute(
                select(User.id, User.password_hash)
                .where(
                    User.role == "admin",
                    or_(
                        func.lower(func.btrim(User.username)) == identifier,
                        func.lower(func.btrim(User.email)) == identifier,
                    ),
                )
                .limit(2)
            )
        ).all()
    candidate = rows[0] if len(rows) == 1 else None
    password_hash = (
        candidate.password_hash if candidate is not None else _dummy_password_hash
    )
    verified = await run_in_threadpool(
        verify_password, payload.password.get_secret_value(), password_hash
    )
    error = None
    async with db.begin():
        user = await lock_user(db, candidate.id) if candidate is not None else None
        if (
            user is None
            or not verified
            or user.role != "admin"
            or user.password_hash != password_hash
        ):
            error = AdminError(
                401, "INVALID_CREDENTIALS", "Invalid username, email or password."
            )
        elif user.status != "active":
            error = AdminError(
                403, "ACCOUNT_LOCKED", "The administrator account is locked."
            )
        if error is None:
            token, expires_in = create_admin_access_token(user, settings)
            result = AdminLoginResponse(
                admin=AdminIdentity(id=user.id, username=user.username),
                access_token=token,
                expires_in=expires_in,
            )
        log_activity(
            db,
            event_type="admin.login",
            result="success" if error is None else "failure",
            actor_user_id=user.id if error is None else None,
            subject_user_id=user.id if user is not None else None,
            reason_code=error.code if error is not None else None,
        )
    if error is not None:
        raise error
    response.headers["Cache-Control"] = "no-store"
    return result


@router.get("/customers")
async def list_customers(
    db: Database,
    admin: CurrentAdmin,
    q: Annotated[str | None, Query(min_length=1, max_length=254)] = None,
    status: CustomerStatus | None = None,
    online: bool | None = None,
    cursor: UUID | None = None,
    limit: PageLimit = 50,
) -> Page[CustomerResponse]:
    query = _customer_query()
    if q is not None:
        query = query.where(
            or_(
                User.username.icontains(q, autoescape=True),
                User.email.icontains(q, autoescape=True),
            )
        )
    if status is not None:
        query = query.where(User.status == status)
    if online is not None:
        query = query.where(
            _live_sessions().where(Session.user_id == User.id).exists() == online
        )
    rows, next_cursor = await _page(db, query, User, cursor, limit)
    return Page(
        items=[_customer_response(*row) for row in rows], next_cursor=next_cursor
    )


@router.post("/customers", status_code=201)
async def create_customer(
    payload: CustomerCreate, db: Database, admin: CurrentAdmin
) -> CustomerResponse:
    password_hash = await run_in_threadpool(
        hash_password, payload.password.get_secret_value()
    )
    async with db.begin():
        plan = (
            await _active_plan(db, payload.subscription.plan_code)
            if payload.subscription
            else None
        )
        now = datetime.now(UTC)
        if payload.subscription is not None:
            _validate_expiry(payload.subscription.expires_at, now)
        user = await db.scalar(
            insert(User)
            .values(
                username=payload.username,
                email=payload.email,
                password_hash=password_hash,
                role="customer",
            )
            .on_conflict_do_nothing()
            .returning(User)
        )
        if user is None:
            raise AdminError(
                409,
                "CUSTOMER_ALREADY_EXISTS",
                "The username or email is already in use.",
            )
        if plan is not None and payload.subscription is not None:
            db.add(
                Subscription(
                    user_id=user.id,
                    plan_id=plan.id,
                    starts_at=now,
                    expires_at=payload.subscription.expires_at,
                )
            )
        log_activity(
            db,
            event_type="admin.customer_created",
            result="success",
            actor_user_id=admin.id,
            subject_user_id=user.id,
            metadata={"plan_code": plan.code} if plan is not None else None,
        )
        return await _customer_by_id(db, user.id)


@router.patch("/customers/{id}")
async def patch_customer(
    id: UUID, payload: CustomerPatch, db: Database, admin: CurrentAdmin
) -> CustomerResponse:
    password_hash = None
    if payload.new_password is not None:
        password_hash = await run_in_threadpool(
            hash_password, payload.new_password.get_secret_value()
        )
    async with db.begin():
        user = await _lock_customer(db, id)
        status_changed = payload.status is not None and user.status != payload.status
        locked = status_changed and payload.status == "locked"
        if status_changed:
            user.status = payload.status
        if password_hash is not None:
            user.password_hash = password_hash
        revoked = 0
        if locked or password_hash is not None:
            user.auth_version += 1
            revoked = await _revoke_sessions(
                db,
                user.id,
                datetime.now(UTC),
                "ACCOUNT_LOCKED" if locked else "SESSION_REVOKED",
            )
        if status_changed:
            log_activity(
                db,
                event_type="admin.customer_locked"
                if locked
                else "admin.customer_unlocked",
                result="success",
                actor_user_id=admin.id,
                subject_user_id=user.id,
                metadata={"revoked_sessions": revoked},
            )
        if password_hash is not None:
            log_activity(
                db,
                event_type="admin.customer_password_changed",
                result="success",
                actor_user_id=admin.id,
                subject_user_id=user.id,
                metadata={"revoked_sessions": revoked},
            )
        return await _customer_by_id(db, user.id)


@router.post("/customers/{id}/subscriptions")
async def set_subscription(
    id: UUID, payload: SubscriptionRequest, db: Database, admin: CurrentAdmin
) -> SubscriptionResponse:
    async with db.begin():
        plan = await _active_plan(db, payload.plan_code)
        user = await _lock_customer(db, id)
        now = datetime.now(UTC)
        current = await _open_subscription(db, user.id)
        same_plan = current is not None and current.plan_id == plan.id
        previous_plan_id = current.plan_id if current is not None else None
        _validate_expiry(
            payload.expires_at, max(now, current.starts_at) if same_plan else now
        )
        if same_plan:
            current.expires_at = payload.expires_at
        else:
            if current is not None:
                current.ended_at = now
                await db.flush()
            current = Subscription(
                user_id=user.id,
                plan_id=plan.id,
                starts_at=now,
                expires_at=payload.expires_at,
            )
            db.add(current)
        revoked = await _enforce_device_limit(db, user.id, plan.max_devices, now)
        await db.execute(
            update(Session)
            .where(
                Session.user_id == user.id,
                Session.revoked_at.is_(None),
                Session.lease_expires_at > payload.expires_at,
            )
            .values(lease_expires_at=payload.expires_at)
        )
        log_activity(
            db,
            event_type="admin.subscription_renewed"
            if same_plan
            else "admin.subscription_changed",
            result="success",
            actor_user_id=admin.id,
            subject_user_id=user.id,
            metadata={
                "plan_code": plan.code,
                "expires_at": payload.expires_at.isoformat(),
                "previous_plan_id": str(previous_plan_id)
                if previous_plan_id is not None
                else None,
                "revoked_device_ids": [str(device_id) for device_id in revoked],
            },
        )
        await db.flush()
        return _subscription_response(current, plan)


@router.get("/plans")
async def list_plans(
    db: Database, admin: CurrentAdmin, cursor: UUID | None = None, limit: PageLimit = 50
) -> Page[PlanResponse]:
    rows, next_cursor = await _page(db, select(Plan), Plan, cursor, limit)
    return Page(
        items=[PlanResponse.model_validate(row[0]) for row in rows],
        next_cursor=next_cursor,
    )


@router.post("/plans", status_code=201)
async def create_plan(
    payload: PlanCreate, db: Database, admin: CurrentAdmin
) -> PlanResponse:
    async with db.begin():
        existing = await db.scalar(
            select(Plan.id).where(func.upper(Plan.code) == payload.code).limit(1)
        )
        if existing is not None:
            raise AdminError(
                409, "PLAN_ALREADY_EXISTS", "The plan code is already in use."
            )
        plan = await db.scalar(
            insert(Plan)
            .values(**payload.model_dump())
            .on_conflict_do_nothing(index_elements=[Plan.code])
            .returning(Plan)
        )
        if plan is None:
            raise AdminError(
                409, "PLAN_ALREADY_EXISTS", "The plan code is already in use."
            )
        log_activity(
            db,
            event_type="admin.plan_created",
            result="success",
            actor_user_id=admin.id,
            metadata={"plan_id": str(plan.id), "plan_code": plan.code},
        )
        return PlanResponse.model_validate(plan)


@router.patch("/plans/{id}")
async def patch_plan(
    id: UUID, payload: PlanPatch, db: Database, admin: CurrentAdmin
) -> PlanResponse:
    try:
        async with db.begin():
            plan = await db.get(Plan, id, with_for_update=True)
            if plan is None:
                raise AdminError(404, "PLAN_NOT_FOUND", "The plan was not found.")
            changes = payload.model_dump(exclude_unset=True)
            if "code" in changes:
                existing = await db.scalar(
                    select(Plan.id)
                    .where(Plan.id != id, func.upper(Plan.code) == changes["code"])
                    .limit(1)
                )
                if existing is not None:
                    raise AdminError(
                        409, "PLAN_ALREADY_EXISTS", "The plan code is already in use."
                    )
            old_limit = plan.max_devices
            for field, value in changes.items():
                setattr(plan, field, value)
            await db.flush()
            if plan.max_devices < old_limit:
                subscribers = (
                    await db.scalars(
                        select(Subscription.user_id)
                        .where(
                            Subscription.plan_id == plan.id,
                            Subscription.ended_at.is_(None),
                        )
                        .order_by(Subscription.user_id)
                    )
                ).all()
                for user_id in subscribers:
                    await lock_user(db, user_id)
                    subscription = await _open_subscription(db, user_id)
                    if subscription is None or subscription.plan_id != plan.id:
                        continue
                    revoked = await _enforce_device_limit(
                        db, user_id, plan.max_devices, datetime.now(UTC)
                    )
                    if revoked:
                        log_activity(
                            db,
                            event_type="admin.device_limit_enforced",
                            result="success",
                            actor_user_id=admin.id,
                            subject_user_id=user_id,
                            metadata={
                                "revoked_device_ids": [
                                    str(device_id) for device_id in revoked
                                ]
                            },
                        )
            log_activity(
                db,
                event_type="admin.plan_updated",
                result="success",
                actor_user_id=admin.id,
                metadata={
                    "plan_id": str(plan.id),
                    "plan_code": plan.code,
                    "changed_fields": sorted(changes),
                },
            )
            return PlanResponse.model_validate(plan)
    except IntegrityError as exc:
        if getattr(exc.orig, "sqlstate", None) == "23505":
            raise AdminError(
                409, "PLAN_ALREADY_EXISTS", "The plan code is already in use."
            ) from exc
        raise


@router.get("/devices")
async def list_devices(
    db: Database,
    admin: CurrentAdmin,
    user_id: UUID | None = None,
    status: Literal["registered", "revoked"] | None = None,
    cursor: UUID | None = None,
    limit: PageLimit = 50,
) -> Page[DeviceResponse]:
    query = select(
        Device, _live_sessions().where(Session.device_id == Device.id).exists()
    )
    if user_id is not None:
        query = query.where(Device.user_id == user_id)
    if status is not None:
        query = query.where(
            Device.revoked_at.is_(None)
            if status == "registered"
            else Device.revoked_at.is_not(None)
        )
    rows, next_cursor = await _page(db, query, Device, cursor, limit)
    return Page(
        items=[
            DeviceResponse(
                id=device.id,
                user_id=device.user_id,
                label=device.label,
                status="revoked" if device.revoked_at is not None else "registered",
                is_online=online,
                registered_at=device.created_at,
                last_seen_at=device.last_seen_at,
                revoked_at=device.revoked_at,
            )
            for device, online in rows
        ],
        next_cursor=next_cursor,
    )


@router.post("/devices/{id}/reset")
async def reset_device(
    id: UUID,
    db: Database,
    admin: CurrentAdmin,
    payload: ResetDeviceRequest | None = None,
) -> ResetDeviceResponse:
    async with db.begin():
        user_id = await db.scalar(select(Device.user_id).where(Device.id == id))
        if user_id is None:
            raise AdminError(404, "DEVICE_NOT_FOUND", "The device was not found.")
        await lock_user(db, user_id)
        device = await db.get(Device, id, populate_existing=True)
        if device is None:
            raise AdminError(404, "DEVICE_NOT_FOUND", "The device was not found.")
        now = datetime.now(UTC)
        revoked_device = int(device.revoked_at is None)
        if revoked_device:
            device.revoked_at = now
        revoked_sessions = await _revoke_sessions(
            db, user_id, now, "DEVICE_REVOKED", device_ids=[id]
        )
        if revoked_device or revoked_sessions:
            log_activity(
                db,
                event_type="admin.device_reset",
                result="success",
                actor_user_id=admin.id,
                subject_user_id=user_id,
                device_id=id,
                reason_code="DEVICE_REVOKED",
                metadata={
                    "reason": payload.reason if payload is not None else None,
                    "revoked_sessions": revoked_sessions,
                },
            )
        return ResetDeviceResponse(
            revoked_devices=revoked_device, revoked_sessions=revoked_sessions
        )


@router.get("/activity-logs")
async def list_activity(
    db: Database,
    admin: CurrentAdmin,
    subject_user_id: UUID | None = None,
    event_type: Annotated[str | None, Query(min_length=1, max_length=64)] = None,
    cursor: UUID | None = None,
    limit: PageLimit = 50,
) -> Page[ActivityResponse]:
    query = select(ActivityLog)
    if subject_user_id is not None:
        query = query.where(ActivityLog.subject_user_id == subject_user_id)
    if event_type is not None:
        query = query.where(ActivityLog.event_type == event_type)
    rows, next_cursor = await _page(db, query, ActivityLog, cursor, limit)
    return Page(
        items=[
            ActivityResponse(
                id=log.id,
                actor_user_id=log.actor_user_id,
                subject_user_id=log.subject_user_id,
                device_id=log.device_id,
                session_id=log.session_id,
                event_type=log.event_type,
                result=log.result,
                reason_code=log.reason_code,
                metadata=log.event_metadata,
                created_at=log.created_at,
            )
            for (log,) in rows
        ],
        next_cursor=next_cursor,
    )
