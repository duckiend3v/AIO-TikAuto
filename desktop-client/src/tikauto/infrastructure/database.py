from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator
from uuid import UUID

from platformdirs import user_data_dir

APP_NAME = "AIO-TikAuto"
APP_AUTHOR = "AIO-TikAuto"

_SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS settings (
        owner_user_id TEXT NOT NULL,
        key TEXT NOT NULL,
        value_json TEXT NOT NULL,
        updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        PRIMARY KEY (owner_user_id, key)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS license_cache (
        owner_user_id TEXT PRIMARY KEY,
        plan_code TEXT NOT NULL,
        subscription_expires_at TEXT NOT NULL,
        max_devices INTEGER NOT NULL CHECK (max_devices >= 1),
        max_accounts INTEGER NOT NULL CHECK (max_accounts >= 0),
        max_workers INTEGER NOT NULL CHECK (max_workers >= 0),
        features_json TEXT NOT NULL CHECK (json_valid(features_json)),
        heartbeat_interval_seconds INTEGER NOT NULL CHECK (heartbeat_interval_seconds > 0),
        server_time TEXT NOT NULL,
        lease_expires_at TEXT NOT NULL,
        synced_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now'))
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS proxies (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        label TEXT NOT NULL,
        scheme TEXT NOT NULL CHECK (scheme IN ('http', 'https', 'socks5')),
        host TEXT NOT NULL,
        port INTEGER NOT NULL CHECK (port BETWEEN 1 AND 65535),
        secret_ref TEXT,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        UNIQUE (id, owner_user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS managed_accounts (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        external_id TEXT NOT NULL,
        username TEXT,
        email TEXT,
        registered_at TEXT,
        country TEXT,
        status TEXT NOT NULL DEFAULT 'imported',
        secret_ref TEXT NOT NULL,
        proxy_id TEXT,
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        FOREIGN KEY (proxy_id, owner_user_id) REFERENCES proxies(id, owner_user_id)
            ON DELETE NO ACTION,
        UNIQUE (owner_user_id, external_id),
        UNIQUE (id, owner_user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS jobs (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        account_id TEXT,
        kind TEXT NOT NULL,
        config_json TEXT NOT NULL CHECK (json_valid(config_json)),
        status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'paused', 'stopped', 'completed', 'failed', 'interrupted')),
        progress_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(progress_json)),
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        started_at TEXT,
        finished_at TEXT,
        FOREIGN KEY (account_id, owner_user_id) REFERENCES managed_accounts(id, owner_user_id)
            ON DELETE NO ACTION,
        UNIQUE (id, owner_user_id)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS job_events (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        job_id TEXT NOT NULL,
        level TEXT NOT NULL CHECK (level IN ('debug', 'info', 'warning', 'error')),
        event_code TEXT NOT NULL,
        message TEXT NOT NULL,
        metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        FOREIGN KEY (job_id, owner_user_id) REFERENCES jobs(id, owner_user_id) ON DELETE CASCADE
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS collected_targets (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        external_id TEXT NOT NULL,
        source TEXT NOT NULL,
        display_name TEXT,
        profile_url TEXT,
        metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
        collected_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        UNIQUE (owner_user_id, external_id, source)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS media_items (
        id TEXT PRIMARY KEY,
        owner_user_id TEXT NOT NULL,
        job_id TEXT,
        external_id TEXT,
        source_url TEXT NOT NULL,
        file_path TEXT,
        status TEXT NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'downloading', 'completed', 'failed')),
        metadata_json TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(metadata_json)),
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
        FOREIGN KEY (job_id, owner_user_id) REFERENCES jobs(id, owner_user_id) ON DELETE NO ACTION
    )
    """,
    "CREATE INDEX IF NOT EXISTS ix_jobs_owner_status ON jobs(owner_user_id, status)",
    "CREATE INDEX IF NOT EXISTS ix_job_events_owner_job_created ON job_events(owner_user_id, job_id, created_at)",
    "CREATE INDEX IF NOT EXISTS ix_targets_owner_collected ON collected_targets(owner_user_id, collected_at)",
    "CREATE INDEX IF NOT EXISTS ix_media_owner_status ON media_items(owner_user_id, status)",
)


def get_database_path(path: str | Path | None = None) -> Path:
    if path is not None:
        return Path(path).expanduser().resolve()
    return Path(user_data_dir(APP_NAME, APP_AUTHOR)) / "aio-tikauto.sqlite3"


class LocalDatabase:
    """SQLite persistence. Every customer-owned row is keyed by owner_user_id."""

    def __init__(self, path: str | Path | None = None) -> None:
        self.path = get_database_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize_lock = threading.Lock()
        self._initialized = False
        self.initialize()

    def connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.path, timeout=15, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        connection.execute("PRAGMA busy_timeout = 15000")
        return connection

    def initialize(self) -> None:
        with self._initialize_lock:
            if self._initialized:
                return
            connection = self.connect()
            try:
                connection.execute("PRAGMA journal_mode = WAL")
                for statement in _SCHEMA:
                    connection.execute(statement)
                connection.execute(
                    """
                    UPDATE jobs
                    SET status = 'interrupted',
                        finished_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
                    WHERE status = 'running'
                    """
                )
            finally:
                connection.close()
            self._initialized = True

    @contextmanager
    def transaction(self, owner_user_id: str | UUID) -> Iterator[_OwnerConnection]:
        owner = str(owner_user_id).strip()
        if not owner:
            raise ValueError("owner_user_id is required")
        connection = self.connect()
        try:
            connection.execute("BEGIN IMMEDIATE")
            yield _OwnerConnection(connection, owner)
            connection.commit()
        except BaseException:
            connection.rollback()
            raise
        finally:
            connection.close()


class _OwnerConnection:
    """Adds a validated owner scope to repository SQL helpers."""

    def __init__(self, connection: sqlite3.Connection, owner_user_id: str) -> None:
        self._connection = connection
        self.owner_user_id = owner_user_id

    def execute(self, sql: str, parameters: tuple | dict = ()) -> sqlite3.Cursor:
        if "owner_user_id" in sql.lower():
            if not isinstance(parameters, dict) or "owner_user_id" not in parameters:
                raise ValueError("Owner-scoped queries must bind :owner_user_id explicitly.")
            parameters = {**parameters, "owner_user_id": self.owner_user_id}
        return self._connection.execute(sql, parameters)

    def save_setting(self, key: str, value: object) -> None:
        self._connection.execute(
            """
            INSERT INTO settings(owner_user_id, key, value_json)
            VALUES (?, ?, ?)
            ON CONFLICT(owner_user_id, key) DO UPDATE SET
                value_json = excluded.value_json,
                updated_at = strftime('%Y-%m-%dT%H:%M:%fZ', 'now')
            """,
            (self.owner_user_id, key, json.dumps(value, ensure_ascii=False)),
        )


_default_database: LocalDatabase | None = None
_default_lock = threading.Lock()


def get_database() -> LocalDatabase:
    global _default_database
    with _default_lock:
        if _default_database is None:
            _default_database = LocalDatabase()
        return _default_database
