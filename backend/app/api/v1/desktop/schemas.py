from enum import StrEnum
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, SecretStr, StringConstraints


class ErrorCode(StrEnum):
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    DEVICE_LIMIT_REACHED = "DEVICE_LIMIT_REACHED"
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
    SUBSCRIPTION_EXPIRED = "SUBSCRIPTION_EXPIRED"
    SUBSCRIPTION_INACTIVE = "SUBSCRIPTION_INACTIVE"
    DEVICE_REVOKED = "DEVICE_REVOKED"
    SESSION_REVOKED = "SESSION_REVOKED"
    ACCESS_TOKEN_EXPIRED = "ACCESS_TOKEN_EXPIRED"
    REFRESH_TOKEN_INVALID = "REFRESH_TOKEN_INVALID"
    VALIDATION_ERROR = "VALIDATION_ERROR"
    SERVICE_UNAVAILABLE = "SERVICE_UNAVAILABLE"
    HTTP_ERROR = "HTTP_ERROR"
    INTERNAL_ERROR = "INTERNAL_ERROR"


class ValidationIssue(BaseModel):
    location: list[str | int]
    type: str


class ErrorDetails(BaseModel):
    max_devices: int | None = None
    registered_devices: int | None = None
    issues: list[ValidationIssue] | None = None


class ErrorInfo(BaseModel):
    code: ErrorCode
    message: str
    details: ErrorDetails = Field(default_factory=ErrorDetails)


class ErrorResponse(BaseModel):
    error: ErrorInfo


class DeviceRequest(BaseModel):
    hwid: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=512)
    ]
    label: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)
    ]


class LoginRequest(BaseModel):
    identifier: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)
    ]
    password: SecretStr = Field(min_length=1, max_length=1024)
    device: DeviceRequest
    app_version: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
    ]


class RefreshRequest(BaseModel):
    refresh_token: SecretStr = Field(min_length=1, max_length=256)


class BearerRequest(BaseModel):
    """Authorization header shared by heartbeat and logout. Both have an empty body."""

    access_token: SecretStr


class DesktopUser(BaseModel):
    id: UUID
    username: str
    email: str


class TokenPair(BaseModel):
    access_token: str
    refresh_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int


class Entitlements(BaseModel):
    plan_code: str
    subscription_expires_at: AwareDatetime
    max_devices: int
    max_accounts: int
    max_workers: int
    features: dict[str, bool]


class HeartbeatResponse(BaseModel):
    entitlements: Entitlements
    heartbeat_interval_seconds: int
    server_time: AwareDatetime
    lease_expires_at: AwareDatetime


class LoginResponse(HeartbeatResponse):
    user: DesktopUser
    device_id: UUID
    tokens: TokenPair


class RefreshResponse(BaseModel):
    tokens: TokenPair
