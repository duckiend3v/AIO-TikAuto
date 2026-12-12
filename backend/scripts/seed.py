"""Create demo plans and accounts with operator-supplied passwords."""

import asyncio
import os
import sys
from datetime import UTC, datetime, timedelta
from getpass import getpass

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.security import hash_password
from app.db.models import Plan, Subscription, User
from app.db.session import SessionLocal, engine

_PLANS = [
    {
        "code": "BASIC",
        "name": "Basic",
        "max_devices": 1,
        "max_accounts": 20,
        "max_workers": 3,
        "feature_flags": {
            "account_import": True,
            "account_warming": False,
            "data_crawler": False,
            "campaign_sender": False,
            "content_posting": False,
            "media_export": True,
        },
    },
    {
        "code": "PRO",
        "name": "Pro",
        "max_devices": 3,
        "max_accounts": 100,
        "max_workers": 8,
        "feature_flags": {
            "account_import": True,
            "account_warming": True,
            "data_crawler": True,
            "campaign_sender": True,
            "content_posting": True,
            "media_export": True,
        },
    },
]


def read_password(variable: str, label: str) -> str:
    password = os.getenv(variable)
    if password is None:
        if not sys.stdin.isatty():
            raise ValueError(f"Set {variable} when running the seed non-interactively.")
        password = getpass(f"{label} password: ")
        if password != getpass(f"Confirm {label} password: "):
            raise ValueError(f"{label} passwords do not match.")
    if not password.strip():
        raise ValueError(f"{label} password is required.")
    return password


async def insert_user(
    db: AsyncSession, *, username: str, email: str, role: str, password_hash: str
) -> User | None:
    created_user = await db.scalar(
        insert(User)
        .values(username=username, email=email, role=role, password_hash=password_hash)
        .on_conflict_do_nothing()
        .returning(User)
    )
    if created_user is not None:
        return created_user

    existing = await db.scalar(
        select(User).where(func.lower(func.btrim(User.username)) == username)
    )
    if (
        existing is None
        or existing.email.strip().lower() != email
        or existing.role != role
    ):
        raise ValueError(
            f"Existing account conflicts with the seed account '{username}'."
        )
    return None


async def seed(admin_password_hash: str, test_password_hash: str) -> None:
    try:
        async with SessionLocal.begin() as db:
            await db.execute(
                insert(Plan)
                .values(_PLANS)
                .on_conflict_do_nothing(index_elements=[Plan.code])
            )
            basic = (await db.scalars(select(Plan).where(Plan.code == "BASIC"))).one()

            await insert_user(
                db,
                username="admin",
                email="admin@tikauto.example",
                role="admin",
                password_hash=admin_password_hash,
            )
            test_user = await insert_user(
                db,
                username="test",
                email="test@tikauto.example",
                role="customer",
                password_hash=test_password_hash,
            )
            if test_user is not None:
                now = datetime.now(UTC)
                db.add(
                    Subscription(
                        user_id=test_user.id,
                        plan_id=basic.id,
                        starts_at=now,
                        expires_at=now + timedelta(days=30),
                    )
                )
    finally:
        await engine.dispose()


def main() -> int:
    try:
        admin_password_hash = hash_password(
            read_password("SEED_ADMIN_PASSWORD", "Admin")
        )
        test_password_hash = hash_password(read_password("SEED_TEST_PASSWORD", "Test"))
        asyncio.run(seed(admin_password_hash, test_password_hash))
    except ValueError as exc:
        print(f"Seed failed: {exc}", file=sys.stderr)
        return 1
    except (SQLAlchemyError, OSError) as exc:
        print(
            f"Seed failed ({type(exc).__name__}). Check DATABASE_URL and migration status.",
            file=sys.stderr,
        )
        return 1
    except (EOFError, KeyboardInterrupt):
        print("Seed canceled.", file=sys.stderr)
        return 1

    print("Seed complete: BASIC, PRO, admin and test.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
