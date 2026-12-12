from __future__ import annotations

import threading
from typing import Any
from urllib.parse import urljoin

import httpx
from pydantic import TypeAdapter, ValidationError

from tikauto.infrastructure.config import DesktopSettings
from tikauto.infrastructure.hwid import get_hwid
from tikauto.infrastructure.secret_store import (
    clear_last_owner,
    clear_tokens,
    get_tokens,
    save_last_owner,
    save_account_identity,
    store_tokens,
)

_REVOKED_CODES = frozenset(
    {
        "ACCOUNT_LOCKED",
        "SUBSCRIPTION_EXPIRED",
        "DEVICE_REVOKED",
        "SESSION_REVOKED",
    }
)
_ERROR_CODES = TypeAdapter(str)


class ApiClientError(Exception):
    def __init__(
        self, status_code: int, code: str, message: str, details: dict[str, Any] | None = None
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.details = details or {}

    @property
    def revokes_license(self) -> bool:
        return self.code in _REVOKED_CODES


class ApiClient:
    def __init__(
        self,
        owner_user_id: str | None = None,
        *,
        settings: DesktopSettings | None = None,
        http_client: httpx.Client | None = None,
    ) -> None:
        self.settings = settings or DesktopSettings()
        self._base_url = str(self.settings.api_base_url).rstrip("/")
        self._owner_user_id = owner_user_id
        self._client = http_client or httpx.Client(
            timeout=httpx.Timeout(15, connect=5),
            headers={"Accept": "application/json"},
        )
        self._owns_client = http_client is None
        self._refresh_lock = threading.Lock()

    @property
    def owner_user_id(self) -> str | None:
        return self._owner_user_id

    def _url(self, path: str) -> str:
        return urljoin(f"{self._base_url}/", path.lstrip("/"))

    @staticmethod
    def _raise_for_error(response: httpx.Response) -> None:
        if response.is_success:
            return
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        code = error.get("code", "HTTP_ERROR")
        message = error.get("message", f"Request failed with HTTP {response.status_code}.")
        try:
            code = _ERROR_CODES.validate_python(code)
        except ValidationError:
            code = "HTTP_ERROR"
        raise ApiClientError(
            response.status_code,
            code,
            str(message),
            error.get("details") if isinstance(error.get("details"), dict) else {},
        )

    def _request(
        self,
        method: str,
        path: str,
        *,
        body: dict[str, Any] | None = None,
        access_token: str | None = None,
    ) -> httpx.Response:
        headers = {"Authorization": f"Bearer {access_token}"} if access_token else {}
        try:
            response = self._client.request(
                method, self._url(path), json=body, headers=headers
            )
        except httpx.HTTPError as exc:
            raise ApiClientError(0, "SERVICE_UNAVAILABLE", "Cannot reach the API server.") from exc
        self._raise_for_error(response)
        return response

    def login(self, identifier: str, password: str, device_label: str) -> dict[str, Any]:
        response = self._request(
            "POST",
            "/api/v1/desktop/auth/login",
            body={
                "identifier": identifier,
                "password": password,
                "device": {"hwid": get_hwid(), "label": device_label},
                "app_version": self.settings.app_version,
            },
        ).json()
        user = response.get("user")
        tokens = response.get("tokens")
        if not isinstance(user, dict) or not user.get("id") or not isinstance(tokens, dict):
            raise ApiClientError(502, "INVALID_RESPONSE", "The API returned an invalid login response.")
        owner_user_id = str(user["id"])
        self._owner_user_id = owner_user_id
        try:
            store_tokens(owner_user_id, tokens["access_token"], tokens["refresh_token"])
            save_last_owner(owner_user_id)
            save_account_identity(
                owner_user_id,
                str(user.get("username", "")),
                str(user.get("email", "")),
            )
        except (KeyError, OSError, RuntimeError) as exc:
            self._owner_user_id = None
            raise ApiClientError(0, "SECRET_STORE_UNAVAILABLE", "Unable to store the sign-in tokens.") from exc
        return response

    def refresh(self) -> dict[str, Any]:
        owner = self._require_owner()
        with self._refresh_lock:
            access, refresh_token = get_tokens(owner)
            if not refresh_token:
                raise ApiClientError(401, "REFRESH_TOKEN_INVALID", "No refresh token is available.")
            try:
                response = self._request(
                    "POST",
                    "/api/v1/desktop/auth/refresh",
                    body={"refresh_token": refresh_token},
                ).json()
            except ApiClientError as exc:
                if exc.code in {"REFRESH_TOKEN_INVALID", "SESSION_REVOKED", "ACCOUNT_LOCKED",
                                "SUBSCRIPTION_EXPIRED", "DEVICE_REVOKED"}:
                    clear_tokens(owner)
                    self._owner_user_id = None
                raise
            tokens = response.get("tokens")
            if not isinstance(tokens, dict) or not tokens.get("access_token") or not tokens.get("refresh_token"):
                raise ApiClientError(502, "INVALID_RESPONSE", "The API returned an invalid token response.")
            store_tokens(owner, tokens["access_token"], tokens["refresh_token"])
            return response

    def heartbeat(self) -> dict[str, Any]:
        owner = self._require_owner()
        access, _ = get_tokens(owner)
        if not access:
            self.refresh()
            access, _ = get_tokens(owner)
            if not access:
                raise ApiClientError(
                    401, "SESSION_REVOKED", "The refreshed access token is unavailable."
                )
        try:
            return self._request("POST", "/api/v1/desktop/heartbeat", access_token=access).json()
        except ApiClientError as exc:
            if exc.code != "ACCESS_TOKEN_EXPIRED":
                raise

        self.refresh()
        access, _ = get_tokens(owner)
        if not access:
            raise ApiClientError(401, "SESSION_REVOKED", "The refreshed access token is unavailable.")
        return self._request("POST", "/api/v1/desktop/heartbeat", access_token=access).json()

    def logout(self) -> None:
        owner = self._require_owner()
        access, _ = get_tokens(owner)
        try:
            if access:
                self._request("POST", "/api/v1/desktop/auth/logout", access_token=access)
        finally:
            clear_tokens(owner)
            clear_last_owner()
            self._owner_user_id = None

    def clear_local_session(self) -> None:
        owner = self._owner_user_id
        if owner:
            clear_tokens(owner)
        clear_last_owner()
        self._owner_user_id = None

    def _require_owner(self) -> str:
        if not self._owner_user_id:
            raise ApiClientError(401, "SESSION_REVOKED", "No Desktop account is signed in.")
        return self._owner_user_id

    def close(self) -> None:
        if self._owns_client:
            self._client.close()

    def __enter__(self) -> ApiClient:
        return self

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None:
        self.close()
