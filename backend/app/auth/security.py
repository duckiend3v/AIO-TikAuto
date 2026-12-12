from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import digest
from secrets import token_urlsafe
from uuid import UUID

import jwt
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerificationError
from jwt import InvalidTokenError

from app.config import Settings, get_settings

_PASSWORD_HASHER = PasswordHasher(type=Type.ID)
_JWT_ALGORITHM = "HS256"
_DESKTOP_SCOPE = "desktop"


@dataclass(frozen=True, slots=True)
class DesktopAccessClaims:
    user_id: UUID
    session_id: UUID
    auth_version: int
    expires_at: datetime


def hash_password(password: str) -> str:
    return _PASSWORD_HASHER.hash(password)


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return _PASSWORD_HASHER.verify(password_hash, password)
    except (InvalidHashError, VerificationError):
        return False


def create_access_token(
    user_id: UUID,
    session_id: UUID,
    auth_version: int,
    *,
    settings: Settings | None = None,
) -> str:
    if type(auth_version) is not int or auth_version < 1:
        raise ValueError("auth_version must be a positive integer")

    config = settings if settings is not None else get_settings()
    issued_at = datetime.now(UTC)
    return jwt.encode(
        {
            "sub": str(user_id),
            "sid": str(session_id),
            "ver": auth_version,
            "scope": _DESKTOP_SCOPE,
            "iat": issued_at,
            "exp": issued_at + timedelta(minutes=config.access_token_expire_minutes),
        },
        config.jwt_secret_key.get_secret_value(),
        algorithm=_JWT_ALGORITHM,
    )


def decode_access_token(
    token: str, *, settings: Settings | None = None
) -> DesktopAccessClaims:
    """Validate a Desktop JWT. The caller must still check the stored session."""
    config = settings if settings is not None else get_settings()
    try:
        claims = jwt.decode(
            token,
            config.jwt_secret_key.get_secret_value(),
            algorithms=[_JWT_ALGORITHM],
            options={"require": ["sub", "sid", "ver", "scope", "iat", "exp"]},
        )
    except (TypeError, ValueError, OverflowError) as exc:
        raise InvalidTokenError("Invalid desktop JWT claim types") from exc

    if claims["scope"] != _DESKTOP_SCOPE:
        raise InvalidTokenError("Invalid desktop JWT scope")
    if type(claims["ver"]) is not int or claims["ver"] < 1:
        raise InvalidTokenError("Invalid desktop JWT auth version")
    if (
        type(claims["iat"]) is not int
        or type(claims["exp"]) is not int
        or claims["exp"] <= claims["iat"]
    ):
        raise InvalidTokenError("Invalid desktop JWT timestamps")
    if not isinstance(claims["sub"], str) or not isinstance(claims["sid"], str):
        raise InvalidTokenError("Invalid desktop JWT identifiers")

    try:
        return DesktopAccessClaims(
            user_id=UUID(claims["sub"]),
            session_id=UUID(claims["sid"]),
            auth_version=claims["ver"],
            expires_at=datetime.fromtimestamp(claims["exp"], UTC),
        )
    except (ValueError, OverflowError, OSError) as exc:
        raise InvalidTokenError("Invalid desktop JWT identifiers or expiry") from exc


def generate_refresh_token() -> str:
    return token_urlsafe(32)


def hash_refresh_token(token: str) -> str:
    return sha256(token.encode("utf-8")).hexdigest()


def make_hwid_digest(
    user_id: UUID, hwid: str, *, settings: Settings | None = None
) -> str:
    normalized_hwid = hwid.strip()
    if not normalized_hwid:
        raise ValueError("HWID is required")

    config = settings if settings is not None else get_settings()
    message = b"tikauto-hwid:v1:" + user_id.bytes + normalized_hwid.encode("utf-8")
    return digest(
        config.hwid_hmac_secret.get_secret_value().encode("utf-8"), message, "sha256"
    ).hex()
