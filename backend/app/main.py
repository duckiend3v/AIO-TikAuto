import os
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DisconnectionError, InterfaceError, OperationalError
from sqlalchemy.exc import TimeoutError as DatabaseTimeout
from starlette.exceptions import HTTPException

from app.api.v1.admin.router import router as admin_router
from app.api.v1.admin.schemas import AdminErrorInfo, AdminErrorResponse
from app.api.v1.desktop.router import MAX_LEASE_SECONDS, DesktopError
from app.api.v1.desktop.router import router as desktop_router
from app.api.v1.desktop.schemas import (
    ErrorCode,
    ErrorDetails,
    ErrorInfo,
    ErrorResponse,
    ValidationIssue,
)
from app.auth.dependencies import AdminError
from app.config import get_settings
from app.db.session import engine
from app.licensing.service import LicensingError

_ERROR_STATUS = {
    ErrorCode.INVALID_CREDENTIALS: 401,
    ErrorCode.ACCESS_TOKEN_EXPIRED: 401,
    ErrorCode.REFRESH_TOKEN_INVALID: 401,
    ErrorCode.SESSION_REVOKED: 401,
    ErrorCode.ACCOUNT_LOCKED: 403,
    ErrorCode.SUBSCRIPTION_EXPIRED: 403,
    ErrorCode.SUBSCRIPTION_INACTIVE: 403,
    ErrorCode.DEVICE_REVOKED: 403,
    ErrorCode.DEVICE_LIMIT_REACHED: 409,
    ErrorCode.VALIDATION_ERROR: 422,
    ErrorCode.SERVICE_UNAVAILABLE: 503,
    ErrorCode.INTERNAL_ERROR: 500,
}


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    if get_settings().heartbeat_interval_seconds >= MAX_LEASE_SECONDS:
        raise ValueError(
            "HEARTBEAT_INTERVAL_SECONDS must be below the 360-second lease cap."
        )
    try:
        yield
    finally:
        await engine.dispose()


app = FastAPI(title="AIO-TikAuto API", version="1.0.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        origin.strip()
        for origin in os.getenv(
            "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
        ).split(",")
        if origin.strip()
    ],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Authorization", "Content-Type"],
)
app.include_router(desktop_router, prefix="/api/v1/desktop")
app.include_router(admin_router, prefix="/api/v1/admin")


def _error_response(
    code: ErrorCode,
    message: str,
    *,
    status: int | None = None,
    details: ErrorDetails | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    status_code = _ERROR_STATUS[code] if status is None else status
    if status_code == 401:
        headers = {"WWW-Authenticate": "Bearer", **(headers or {})}
    body = ErrorResponse(
        error=ErrorInfo(code=code, message=message, details=details or ErrorDetails())
    )
    return JSONResponse(
        status_code=status_code,
        content=body.model_dump(mode="json", exclude_none=True),
        headers=headers,
    )


@app.exception_handler(DesktopError)
@app.exception_handler(LicensingError)
async def desktop_error(
    request: Request, exc: DesktopError | LicensingError
) -> JSONResponse:
    details = ErrorDetails(**exc.details) if isinstance(exc, LicensingError) else None
    return _error_response(ErrorCode(exc.code), str(exc), details=details)


@app.exception_handler(AdminError)
async def admin_error(request: Request, exc: AdminError) -> JSONResponse:
    body = AdminErrorResponse(error=AdminErrorInfo(code=exc.code, message=str(exc)))
    return JSONResponse(
        status_code=exc.status_code,
        content=body.model_dump(mode="json"),
        headers={"WWW-Authenticate": "Bearer"} if exc.status_code == 401 else None,
    )


@app.exception_handler(RequestValidationError)
async def validation_error(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    issues = [
        ValidationIssue(location=list(error["loc"]), type=error["type"])
        for error in exc.errors()
    ]
    return _error_response(
        ErrorCode.VALIDATION_ERROR,
        "The request has invalid fields.",
        details=ErrorDetails(issues=issues),
    )


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
    return _error_response(
        ErrorCode.HTTP_ERROR,
        str(exc.detail),
        status=exc.status_code,
        headers=exc.headers,
    )


@app.exception_handler(ConnectionError)
@app.exception_handler(DatabaseTimeout)
@app.exception_handler(OperationalError)
@app.exception_handler(InterfaceError)
@app.exception_handler(DisconnectionError)
async def database_unavailable(request: Request, exc: Exception) -> JSONResponse:
    return _error_response(
        ErrorCode.SERVICE_UNAVAILABLE, "The service is temporarily unavailable."
    )


@app.exception_handler(500)
async def internal_error(request: Request, exc: Exception) -> JSONResponse:
    return _error_response(
        ErrorCode.INTERNAL_ERROR, "The request could not be completed."
    )
