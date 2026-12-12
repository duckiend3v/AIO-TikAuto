"""Infrastructure settings re-export for backward compatibility across modules."""
from __future__ import annotations

from tikauto.config import (
    APP_DISPLAY_NAME,
    APP_NAME,
    APP_PUBLISHER,
    APP_VERSION,
    DEFAULT_DEV_API_URL,
    DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
    DEFAULT_PRODUCTION_API_URL,
    DesktopSettings,
    get_app_data_dir,
    get_bundle_dir,
    get_executable_dir,
    get_settings,
    is_frozen,
    resolve_env_files,
)

__all__ = [
    "APP_DISPLAY_NAME",
    "APP_NAME",
    "APP_PUBLISHER",
    "APP_VERSION",
    "DEFAULT_DEV_API_URL",
    "DEFAULT_HEARTBEAT_INTERVAL_SECONDS",
    "DEFAULT_PRODUCTION_API_URL",
    "DesktopSettings",
    "get_app_data_dir",
    "get_bundle_dir",
    "get_executable_dir",
    "get_settings",
    "is_frozen",
    "resolve_env_files",
]
