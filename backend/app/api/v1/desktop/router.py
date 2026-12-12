from datetime import UTC, datetime, timedelta
from hmac import compare_digest
from typing import Annotated
from uuid import UUID, uuid4

import jwt
from fastapi import APIRouter, Depends, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.v1.desktop.schemas import (
    BearerRequest,
    DesktopUser,
    Entitlements,
    ErrorCode,
    ErrorResponse,
    HeartbeatResponse,
    LoginRequest,
    LoginResponse,
    RefreshRequest,
    RefreshResponse,
    TokenPair,
)
from app.audit.service import log_activity
from app.auth.security import (
    DesktopAccessClaims,
    decode_access_token,
    generate_refresh_token,
    hash_password,
    hash_refresh_token,
    verify_password,
)
from app.config import Settings, get_settings
from app.db.models import Device, Session, User
from app.db.session import get_db
from app.devices.service import register_device
from app.licensing.service import (
    ActiveSubscription,
    LicensingError,
    lock_user,
    require_active_subscription,
)

router = APIRouter(
    tags=["Desktop"],
    responses={status: {"model": ErrorResponse} for status in (401, 403, 422, 503)},
)
_bearer = HTTPBearer(auto_error=False, scheme_name="DesktopBearer", bearerFormat="JWT")
_dummy_password_hash = hash_password(generate_refresh_token())
MAX_LEASE_SECONDS = 360

Database = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]


class DesktopError(Exception):
    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code


def _access_claims(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    settings: AppSettings,
) -> DesktopAccessClaims:
    if credentials is None:
        raise DesktopError(
            ErrorCode.SESSION_REVOKED, "A Desktop access token is required."
        )
    request = BearerRequest(access_token=credentials.credentials)
    try:
        return decode_access_token(
            request.access_token.get_secret_value(), settings=settings
        )
    except jwt.ExpiredSignatureError as exc:
        raise DesktopError(
            ErrorCode.ACCESS_TOKEN_EXPIRED, "The access token has expired."
        ) from exc
    except jwt.InvalidTokenError as exc:
        raise DesktopError(
            ErrorCode.SESSION_REVOKED, "The access token is invalid."
        ) from exc


AccessClaims = Annotated[DesktopAccessClaims, Depends(_access_claims)]


def _issue_tokens(
    session: Session, refresh_token: str, settings: Settings
) -> TokenPair:
    issued_at = datetime.now(UTC)
    expires_in = settings.access_token_expire_minutes * 60
    access_token = jwt.encode(
        {
            "sub": str(session.user_id),
            "sid": str(session.id),
            "ver": session.auth_version,
            "scope": "desktop",
            "iat": issued_at,
            "exp": issued_at + timedelta(seconds=expires_in),
            # A rotation within the same second still issues a distinct JWT.
            "jti": str(uuid4()),
        },
        settings.jwt_secret_key.get_secret_value(),
        algorithm="HS256",
    )
    return TokenPair(
        access_token=access_token, refresh_token=refresh_token, expires_in=expires_in
    )


def _lease_deadline(
    now: datetime,
    session_expires_at: datetime,
    license: ActiveSubscription,
    settings: Settings,
) -> datetime:
    return min(
        now
        + timedelta(seconds=min(settings.lease_duration_seconds, MAX_LEASE_SECONDS)),
        license.subscription.expires_at,
        session_expires_at,
    )


def _entitlements(license: ActiveSubscription) -> Entitlements:
    plan = license.plan
    return Entitlements(
        plan_code=plan.code,
        subscription_expires_at=license.subscription.expires_at,
        max_devices=plan.max_devices,
        max_accounts=plan.max_accounts,
        max_workers=plan.max_workers,
        features=plan.feature_flags,
    )


async def _load_session(
    db: AsyncSession, *, user_id: UUID, session_id: UUID
) -> tuple[User, Session] | None:
    # All Desktop writes lock users first, in the same order as device registration.
    user = await lock_user(db, user_id)
    if user is None:
        return None
    session = await db.get(Session, session_id, populate_existing=True)
    if session is None or session.user_id != user.id:
        return None
    return user, session


async def _access_session(
    db: AsyncSession, claims: DesktopAccessClaims
) -> tuple[User, Session]:
    result = await _load_session(
        db, user_id=claims.user_id, session_id=claims.session_id
    )
    if result is None or result[1].auth_version != claims.auth_version:
        raise DesktopError(ErrorCode.SESSION_REVOKED, "The session is no longer valid.")
    if claims.expires_at <= datetime.now(UTC):
        raise DesktopError(
            ErrorCode.ACCESS_TOKEN_EXPIRED, "The access token has expired."
        )
    return result


async def _require_session_license(
    db: AsyncSession, user: User, session: Session
) -> tuple[Device, ActiveSubscription]:
    if user.status == "locked":
        raise DesktopError(ErrorCode.ACCOUNT_LOCKED, "The account is locked.")
    device = await db.get(Device, session.device_id, populate_existing=True)
    if device is None or device.revoked_at is not None:
        raise DesktopError(
            ErrorCode.DEVICE_REVOKED, "The device registration has been revoked."
        )
    if (
        user.role != "customer"
        or session.auth_version != user.auth_version
        or session.revoked_at is not None
        or session.expires_at <= datetime.now(UTC)
    ):
        raise DesktopError(ErrorCode.SESSION_REVOKED, "The session is no longer valid.")
    return device, await require_active_subscription(db, user)


@router.post("/login", include_in_schema=False)
@router.post("/auth/login", responses={409: {"model": ErrorResponse}})
async def login(
    payload: LoginRequest, db: Database, settings: AppSettings, response: Response
) -> LoginResponse:
    normalized = func.lower(payload.identifier)
    async with db.begin():
        candidates = (
            await db.execute(
                select(User.id, User.password_hash)
                .where(
                    User.role == "customer",
                    or_(
                        func.lower(func.btrim(User.username)) == normalized,
                        func.lower(func.btrim(User.email)) == normalized,
                    ),
                )
                .limit(2)
            )
        ).all()
    candidate = candidates[0] if len(candidates) == 1 else None
    password_hash = (
        candidate.password_hash if candidate is not None else _dummy_password_hash
    )
    valid_password = await run_in_threadpool(
        verify_password, payload.password.get_secret_value(), password_hash
    )

    try:
        async with db.begin():
            if candidate is None or not valid_password:
                raise DesktopError(
                    ErrorCode.INVALID_CREDENTIALS,
                    "Invalid username, email or password.",
                )
            user = await lock_user(db, candidate.id)
            if (
                user is None
                or user.role != "customer"
                or user.password_hash != password_hash
            ):
                raise DesktopError(
                    ErrorCode.INVALID_CREDENTIALS,
                    "Invalid username, email or password.",
                )

            registration = await register_device(
                db,
                user_id=user.id,
                hwid=payload.device.hwid,
                label=payload.device.label,
            )
            now = datetime.now(UTC)
            if registration.license.subscription.expires_at <= now:
                raise DesktopError(
                    ErrorCode.SUBSCRIPTION_EXPIRED, "The subscription has expired."
                )

            await db.execute(
                update(Session)
                .where(
                    Session.device_id == registration.device.id,
                    Session.revoked_at.is_(None),
                )
                .values(revoked_at=now, revoked_reason="SESSION_REVOKED")
            )
            refresh_token = generate_refresh_token()
            expires_at = now + timedelta(days=settings.refresh_token_expire_days)
            session = Session(
                user_id=user.id,
                device_id=registration.device.id,
                auth_version=user.auth_version,
                refresh_token_hash=hash_refresh_token(refresh_token),
                created_at=now,
                expires_at=expires_at,
                last_seen_at=now,
                lease_expires_at=_lease_deadline(
                    now, expires_at, registration.license, settings
                ),
            )
            db.add(session)
            await db.flush()
            log_activity(
                db,
                event_type="desktop.login",
                result="success",
                actor_user_id=user.id,
                subject_user_id=user.id,
                device_id=session.device_id,
                session_id=session.id,
            )
            result = LoginResponse(
                user=DesktopUser(id=user.id, username=user.username, email=user.email),
                device_id=session.device_id,
                tokens=_issue_tokens(session, refresh_token, settings),
                entitlements=_entitlements(registration.license),
                heartbeat_interval_seconds=settings.heartbeat_interval_seconds,
                server_time=now,
                lease_expires_at=session.lease_expires_at,
            )
    except (DesktopError, LicensingError) as exc:
        # Keep failed-login audit events after rolling back any device or session changes.
        async with db.begin():
            subject = (
                await lock_user(db, candidate.id) if candidate is not None else None
            )
            log_activity(
                db,
                event_type="desktop.login",
                result="failure",
                subject_user_id=subject.id if subject is not None else None,
                reason_code=exc.code,
            )
        raise

    response.headers["Cache-Control"] = "no-store"
    return result


@router.post("/refresh", include_in_schema=False)
@router.post("/auth/refresh")
async def refresh(
    payload: RefreshRequest, db: Database, settings: AppSettings, response: Response
) -> RefreshResponse:
    digest = hash_refresh_token(payload.refresh_token.get_secret_value())
    async with db.begin():
        match = (
            await db.execute(
                select(Session.user_id, Session.id).where(
                    Session.refresh_token_hash == digest
                )
            )
        ).one_or_none()
        if match is None:
            raise DesktopError(
                ErrorCode.REFRESH_TOKEN_INVALID, "The refresh token is invalid."
            )
        result = await _load_session(db, user_id=match.user_id, session_id=match.id)
        if result is None or not compare_digest(result[1].refresh_token_hash, digest):
            raise DesktopError(
                ErrorCode.REFRESH_TOKEN_INVALID, "The refresh token is invalid."
            )

        user, session = result
        await _require_session_license(db, user, session)
        refresh_token = generate_refresh_token()
        session.refresh_token_hash = hash_refresh_token(refresh_token)
        tokens = _issue_tokens(session, refresh_token, settings)

    response.headers["Cache-Control"] = "no-store"
    return RefreshResponse(tokens=tokens)


@router.post("/heartbeat")
async def heartbeat(
    claims: AccessClaims, db: Database, settings: AppSettings
) -> HeartbeatResponse:
    async with db.begin():
        user, session = await _access_session(db, claims)
        device, active_license = await _require_session_license(db, user, session)
        now = datetime.now(UTC)
        if active_license.subscription.expires_at <= now:
            raise DesktopError(
                ErrorCode.SUBSCRIPTION_EXPIRED, "The subscription has expired."
            )
        if session.expires_at <= now:
            raise DesktopError(
                ErrorCode.SESSION_REVOKED, "The session is no longer valid."
            )
        session.last_seen_at = now
        device.last_seen_at = now
        session.lease_expires_at = _lease_deadline(
            now, session.expires_at, active_license, settings
        )
        return HeartbeatResponse(
            entitlements=_entitlements(active_license),
            heartbeat_interval_seconds=settings.heartbeat_interval_seconds,
            server_time=now,
            lease_expires_at=session.lease_expires_at,
        )


@router.post("/logout", status_code=204, include_in_schema=False)
@router.post("/auth/logout", status_code=204)
async def logout(claims: AccessClaims, db: Database) -> Response:
    async with db.begin():
        user, session = await _access_session(db, claims)
        if session.revoked_at is None:
            session.revoked_at = datetime.now(UTC)
            session.revoked_reason = "LOGOUT"
            log_activity(
                db,
                event_type="desktop.logout",
                result="success",
                actor_user_id=user.id,
                subject_user_id=user.id,
                device_id=session.device_id,
                session_id=session.id,
            )
    return Response(status_code=204)
