from __future__ import annotations

import keyring

SERVICE_NAME = "AIO-TikAuto"
_ALLOWED_KINDS = frozenset(
    {"access_token", "refresh_token", "account_secret", "proxy_secret", "username", "password"}
)
_LOCAL_OWNER = "_local"


def _username(owner_user_id: str, kind: str, reference: str) -> str:
    if kind not in _ALLOWED_KINDS:
        raise ValueError("Unsupported secret kind.")
    parts = (owner_user_id.strip(), reference.strip())
    if not all(parts):
        raise ValueError("Owner and secret reference are required.")
    return f"{parts[0]}:{kind}:{parts[1]}"


def store_secret(owner_user_id: str, kind: str, reference: str, value: str) -> None:
    if not value:
        raise ValueError("Secret value cannot be empty.")
    keyring.set_password(SERVICE_NAME, _username(owner_user_id, kind, reference), value)


def get_secret(owner_user_id: str, kind: str, reference: str) -> str | None:
    return keyring.get_password(SERVICE_NAME, _username(owner_user_id, kind, reference))


def delete_secret(owner_user_id: str, kind: str, reference: str) -> None:
    username = _username(owner_user_id, kind, reference)
    try:
        keyring.delete_password(SERVICE_NAME, username)
    except keyring.errors.PasswordDeleteError:
        pass


def store_tokens(owner_user_id: str, access_token: str, refresh_token: str) -> None:
    store_secret(owner_user_id, "access_token", "current", access_token)
    store_secret(owner_user_id, "refresh_token", "current", refresh_token)


def get_tokens(owner_user_id: str) -> tuple[str | None, str | None]:
    return (
        get_secret(owner_user_id, "access_token", "current"),
        get_secret(owner_user_id, "refresh_token", "current"),
    )


def clear_tokens(owner_user_id: str) -> None:
    delete_secret(owner_user_id, "access_token", "current")
    delete_secret(owner_user_id, "refresh_token", "current")


def save_remembered_login(identifier: str, password: str) -> None:
    store_secret(_LOCAL_OWNER, "username", "remembered", identifier)
    store_secret(_LOCAL_OWNER, "password", "remembered", password)


def get_remembered_login() -> tuple[str, str] | None:
    identifier = get_secret(_LOCAL_OWNER, "username", "remembered")
    password = get_secret(_LOCAL_OWNER, "password", "remembered")
    return (identifier, password) if identifier is not None and password is not None else None


def clear_remembered_login() -> None:
    delete_secret(_LOCAL_OWNER, "username", "remembered")
    delete_secret(_LOCAL_OWNER, "password", "remembered")


def save_last_owner(owner_user_id: str) -> None:
    store_secret(_LOCAL_OWNER, "username", "last_owner", owner_user_id)


def get_last_owner() -> str | None:
    return get_secret(_LOCAL_OWNER, "username", "last_owner")


def clear_last_owner() -> None:
    delete_secret(_LOCAL_OWNER, "username", "last_owner")


def save_account_identity(owner_user_id: str, username: str, email: str) -> None:
    store_secret(owner_user_id, "username", "account_name", username)
    store_secret(owner_user_id, "username", "account_email", email)


def get_account_identity(owner_user_id: str) -> dict[str, str]:
    return {
        "id": owner_user_id,
        "username": get_secret(owner_user_id, "username", "account_name") or "Tài khoản",
        "email": get_secret(owner_user_id, "username", "account_email") or "",
    }
