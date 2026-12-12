import hmac
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID, uuid4

import jwt
from fastapi import Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings, get_settings
from app.db.models import User
from app.db.session import get_db


class AdminError(Exception):
    def __init__(self, status_code: int, code: str, message: str) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


Database = Annotated[AsyncSession, Depends(get_db)]
AppSettings = Annotated[Settings, Depends(get_settings)]
_admin_bearer = HTTPBearer(
    auto_error=False, scheme_name="AdminBearer", bearerFormat="JWT"
)
_ADMIN_SCOPE = "admin"
_JWT_ALGORITHM = "HS256"


def _admin_key(settings: Settings) -> bytes:
    return hmac.digest(
        settings.jwt_secret_key.get_secret_value().encode(),
        b"aio-tikauto:admin-jwt:v1",
        "sha256",
    )


def create_admin_access_token(user: User, settings: Settings) -> tuple[str, int]:
    issued_at = datetime.now(UTC)
    expires_in = settings.access_token_expire_minutes * 60
    token = jwt.encode(
        {
            "sub": str(user.id),
            "scope": _ADMIN_SCOPE,
            "ver": user.auth_version,
            "iat": issued_at,
            "exp": issued_at + timedelta(seconds=expires_in),
            "jti": str(uuid4()),
        },
        _admin_key(settings),
        algorithm=_JWT_ALGORITHM,
    )
    return token, expires_in


async def get_current_admin_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_admin_bearer)],
    db: Database,
    settings: AppSettings,
) -> User:
    if credentials is None:
        raise AdminError(
            401, "ADMIN_TOKEN_INVALID", "An Admin access token is required."
        )
    try:
        claims = jwt.decode(
            credentials.credentials,
            _admin_key(settings),
            algorithms=[_JWT_ALGORITHM],
            options={"require": ["sub", "scope", "ver", "iat", "exp"]},
        )
        if claims["scope"] != _ADMIN_SCOPE or type(claims["ver"]) is not int:
            raise jwt.InvalidTokenError("Invalid Admin claims")
        user_id = UUID(claims["sub"])
    except jwt.ExpiredSignatureError as exc:
        raise AdminError(
            401, "ACCESS_TOKEN_EXPIRED", "The Admin access token has expired."
        ) from exc
    except (jwt.InvalidTokenError, TypeError, ValueError, OverflowError) as exc:
        raise AdminError(
            401, "ADMIN_TOKEN_INVALID", "The Admin access token is invalid."
        ) from exc

    async with db.begin():
        user = await db.get(User, user_id)
        if user is None or user.auth_version != claims["ver"]:
            raise AdminError(
                401, "ADMIN_TOKEN_INVALID", "The Admin access token is no longer valid."
            )
        if user.role != "admin":
            raise AdminError(
                403, "ADMIN_REQUIRED", "An administrator account is required."
            )
        if user.status != "active":
            raise AdminError(
                403, "ACCOUNT_LOCKED", "The administrator account is locked."
            )
    return user
