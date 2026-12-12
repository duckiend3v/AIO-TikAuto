from typing import Annotated, Any, Generic, Literal, Self, TypeVar
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    SecretStr,
    StrictBool,
    StringConstraints,
    model_validator,
)
from pydantic.json_schema import SkipJsonSchema

Identifier = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=254)
]
Username = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)
]
Password = Annotated[SecretStr, Field(min_length=1, max_length=1024)]
Email = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, max_length=254, pattern=r"^[^\s@]+@[^\s@]+\.[^\s@]+$"
    ),
]
PlanCode = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True, to_upper=True, min_length=1, max_length=32
    ),
]
PlanName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
]
DevicePolicy = Literal["reject_new", "replace_oldest"]
CustomerStatus = Literal["active", "locked"]
MaxDevices = Annotated[int, Field(ge=1, le=2147483647)]
Quota = Annotated[int, Field(ge=0, le=2147483647)]


class RequestModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PatchModel(RequestModel):
    @model_validator(mode="after")
    def require_changes(self) -> Self:
        if not self.model_fields_set or any(
            getattr(self, field) is None for field in self.model_fields_set
        ):
            raise ValueError(
                "Supply at least one field and omit fields that are unchanged."
            )
        return self


class AdminLoginRequest(RequestModel):
    identifier: Identifier
    password: Password


class AdminIdentity(BaseModel):
    id: UUID
    username: str
    role: Literal["admin"] = "admin"


class AdminLoginResponse(BaseModel):
    admin: AdminIdentity
    access_token: str
    token_type: Literal["Bearer"] = "Bearer"
    expires_in: int


class SubscriptionRequest(RequestModel):
    plan_code: PlanCode
    expires_at: AwareDatetime


class SubscriptionResponse(BaseModel):
    id: UUID
    plan_code: str
    starts_at: AwareDatetime
    expires_at: AwareDatetime
    status: Literal["active", "expired", "scheduled", "inactive"]


class CustomerCreate(RequestModel):
    username: Username
    email: Email
    password: Password
    subscription: SubscriptionRequest | None = None


class CustomerPatch(PatchModel):
    status: CustomerStatus | SkipJsonSchema[None] = None
    new_password: Password | SkipJsonSchema[None] = None


class CustomerResponse(BaseModel):
    id: UUID
    username: str
    email: str
    status: CustomerStatus
    is_online: bool
    last_seen_at: AwareDatetime | None
    subscription: SubscriptionResponse | None
    created_at: AwareDatetime


class PlanCreate(RequestModel):
    code: PlanCode
    name: PlanName
    max_devices: MaxDevices
    max_accounts: Quota
    max_workers: Quota
    device_limit_policy: DevicePolicy = "reject_new"
    feature_flags: dict[str, StrictBool] = Field(default_factory=dict)
    is_active: bool = True


class PlanPatch(PatchModel):
    code: PlanCode | SkipJsonSchema[None] = None
    name: PlanName | SkipJsonSchema[None] = None
    max_devices: MaxDevices | SkipJsonSchema[None] = None
    max_accounts: Quota | SkipJsonSchema[None] = None
    max_workers: Quota | SkipJsonSchema[None] = None
    device_limit_policy: DevicePolicy | SkipJsonSchema[None] = None
    feature_flags: dict[str, StrictBool] | SkipJsonSchema[None] = None
    is_active: bool | SkipJsonSchema[None] = None


class PlanResponse(PlanCreate):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    code: str
    created_at: AwareDatetime


class DeviceResponse(BaseModel):
    id: UUID
    user_id: UUID
    label: str
    status: Literal["registered", "revoked"]
    is_online: bool
    registered_at: AwareDatetime
    last_seen_at: AwareDatetime | None
    revoked_at: AwareDatetime | None


class ResetDeviceRequest(RequestModel):
    reason: (
        Annotated[
            str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)
        ]
        | None
    ) = None


class ResetDeviceResponse(BaseModel):
    revoked_devices: int
    revoked_sessions: int


class ActivityResponse(BaseModel):
    id: UUID
    actor_user_id: UUID | None
    subject_user_id: UUID | None
    device_id: UUID | None
    session_id: UUID | None
    event_type: str
    result: Literal["success", "failure"]
    reason_code: str | None
    metadata: dict[str, Any]
    created_at: AwareDatetime


T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    next_cursor: UUID | None


class AdminErrorInfo(BaseModel):
    code: str
    message: str
    details: dict[str, Any] = Field(default_factory=dict)


class AdminErrorResponse(BaseModel):
    error: AdminErrorInfo
