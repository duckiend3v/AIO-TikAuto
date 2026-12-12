from functools import lru_cache
from pathlib import Path
from typing import Self

from pydantic import Field, PositiveInt, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError


class DatabaseSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=Path(__file__).resolve().parents[1] / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        hide_input_in_errors=True,
    )

    database_url: str = Field(repr=False)

    @field_validator("database_url")
    @classmethod
    def validate_database_url(cls, value: str) -> str:
        try:
            url = make_url(value)
        except ArgumentError as exc:
            raise ValueError("DATABASE_URL must be a valid PostgreSQL URL") from exc
        if url.drivername != "postgresql+asyncpg" or not url.database:
            raise ValueError(
                "DATABASE_URL must specify postgresql+asyncpg and a database name"
            )
        return value


class Settings(DatabaseSettings):
    jwt_secret_key: SecretStr = Field(min_length=32)
    hwid_hmac_secret: SecretStr = Field(min_length=32)
    access_token_expire_minutes: PositiveInt = 15
    refresh_token_expire_days: PositiveInt = 30
    heartbeat_interval_seconds: PositiveInt = 300
    lease_duration_seconds: PositiveInt = 360

    @model_validator(mode="after")
    def validate_lease_duration(self) -> Self:
        if self.lease_duration_seconds <= self.heartbeat_interval_seconds:
            raise ValueError(
                "LEASE_DURATION_SECONDS must exceed HEARTBEAT_INTERVAL_SECONDS"
            )
        return self


@lru_cache
def get_settings() -> Settings:
    return Settings()
