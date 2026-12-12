"""Centralized application configuration supporting development and frozen Windows builds."""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

from platformdirs import user_data_dir
from pydantic import Field, HttpUrl
from pydantic_settings import BaseSettings, SettingsConfigDict

APP_NAME = "AIO-TikAuto"
APP_DISPLAY_NAME = "AIO-TikAuto Desktop"
APP_PUBLISHER = "AIO-TikAuto"
APP_VERSION = "1.0.0"

DEFAULT_DEV_API_URL = "http://127.0.0.1:8000"
DEFAULT_PRODUCTION_API_URL = "https://api.aio-tikauto.com"
DEFAULT_HEARTBEAT_INTERVAL_SECONDS = 300


def is_frozen() -> bool:
    """Return True when running inside a PyInstaller-packaged executable."""
    return bool(getattr(sys, "frozen", False))


def get_bundle_dir() -> Path:
    """
    Resolve the bundle/project root safely across dev source and frozen builds.
    In PyInstaller --onedir builds, bundled data files live under sys._MEIPASS.
    """
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def get_executable_dir() -> Path:
    """Return the directory containing the .exe (frozen) or project root (dev)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return get_bundle_dir()


def get_app_data_dir() -> Path:
    """Return the persistent per-user data directory (%LOCALAPPDATA%\\AIO-TikAuto)."""
    return Path(user_data_dir(APP_NAME, APP_PUBLISHER))


def resolve_env_files() -> tuple[str, ...]:
    """
    Locate active .env files in ascending priority order:
      - Frozen mode: embedded production.env -> executable dir .env -> AppData .env
      - Dev mode: desktop-client/.env (if present)
    Customers do not need to create any .env file manually.
    """
    candidates: list[Path] = []
    if is_frozen():
        candidates.extend([
            get_bundle_dir() / "production.env",
            get_executable_dir() / ".env",
            get_app_data_dir() / ".env",
        ])
    else:
        candidates.append(get_bundle_dir() / ".env")

    return tuple(str(path) for path in candidates if path.is_file())


class DesktopSettings(BaseSettings):
    """Runtime settings with production defaults embedded for packaged releases."""

    model_config = SettingsConfigDict(
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = APP_NAME
    app_version: str = APP_VERSION
    environment: str = Field(
        default_factory=lambda: "production" if is_frozen() else "development"
    )
    api_base_url: HttpUrl = Field(
        default_factory=lambda: (
            DEFAULT_PRODUCTION_API_URL if is_frozen() else DEFAULT_DEV_API_URL
        )
    )
    heartbeat_interval_seconds: int = Field(
        default=DEFAULT_HEARTBEAT_INTERVAL_SECONDS,
        gt=0,
    )

    def __init__(self, **values: Any) -> None:
        if "_env_file" not in values:
            env_files = resolve_env_files()
            values["_env_file"] = env_files if env_files else None
        super().__init__(**values)


def get_settings() -> DesktopSettings:
    """Create a fresh DesktopSettings instance bound to resolved runtime env files."""
    return DesktopSettings()
