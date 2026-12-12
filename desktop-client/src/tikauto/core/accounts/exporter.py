"""Account exporter: metadata-only CSV/Excel or encrypted file with secrets."""
from __future__ import annotations

import base64
import csv
import io
import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Sequence

from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.infrastructure.secret_store import get_secret


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

@dataclass
class ExportedAccount:
    """A single account row ready for export."""
    id: str
    external_id: str
    username: str
    email: str
    country: str
    status: str
    proxy_label: str
    secret_ref: str
    # Optional secret fields (populated only for "include secrets" export)
    password: str = ""
    two_fa: str = ""
    cookie: str = ""
    passmail: str = ""
    oauth2: str = ""


# ---------------------------------------------------------------------------
# Reading accounts from DB
# ---------------------------------------------------------------------------

def _load_accounts(
    owner_user_id: str,
    account_ids: list[str] | None = None,
    db: LocalDatabase | None = None,
) -> list[ExportedAccount]:
    """Load account metadata from SQLite, optionally filtered by IDs."""
    database = db or get_database()
    conn = database.connect()
    try:
        if account_ids:
            placeholders = ",".join("?" for _ in account_ids)
            rows = conn.execute(
                f"""
                SELECT a.id, a.external_id, a.username, a.email, a.country,
                       a.status, a.secret_ref,
                       COALESCE(p.label, '') AS proxy_label
                FROM managed_accounts a
                LEFT JOIN proxies p ON a.proxy_id = p.id AND a.owner_user_id = p.owner_user_id
                WHERE a.owner_user_id = ? AND a.id IN ({placeholders})
                ORDER BY a.created_at
                """,
                (owner_user_id, *account_ids),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT a.id, a.external_id, a.username, a.email, a.country,
                       a.status, a.secret_ref,
                       COALESCE(p.label, '') AS proxy_label
                FROM managed_accounts a
                LEFT JOIN proxies p ON a.proxy_id = p.id AND a.owner_user_id = p.owner_user_id
                WHERE a.owner_user_id = ?
                ORDER BY a.created_at
                """,
                (owner_user_id,),
            ).fetchall()
    finally:
        conn.close()

    return [
        ExportedAccount(
            id=r["id"],
            external_id=r["external_id"],
            username=r["username"] or "",
            email=r["email"] or "",
            country=r["country"] or "",
            status=r["status"],
            proxy_label=r["proxy_label"],
            secret_ref=r["secret_ref"],
        )
        for r in rows
    ]


def _populate_secrets(owner_user_id: str, accounts: list[ExportedAccount]) -> None:
    """Fetch secret values from Windows Credential Manager."""
    for acct in accounts:
        ref = acct.secret_ref
        acct.password = get_secret(owner_user_id, "account_secret", f"{ref}:password") or ""
        acct.two_fa = get_secret(owner_user_id, "account_secret", f"{ref}:2fa") or ""
        acct.cookie = get_secret(owner_user_id, "account_secret", f"{ref}:cookie") or ""
        acct.passmail = get_secret(owner_user_id, "account_secret", f"{ref}:passmail") or ""
        acct.oauth2 = get_secret(owner_user_id, "account_secret", f"{ref}:oauth2") or ""


# ---------------------------------------------------------------------------
# CSV export (metadata only)
# ---------------------------------------------------------------------------

_META_HEADERS = ["UID", "Username", "Email", "Country", "Status", "Proxy"]
_SECRET_HEADERS = _META_HEADERS + ["Password", "2FA", "Cookie", "PassMail", "OAuth2"]


def export_csv(
    owner_user_id: str,
    output_path: str | Path,
    account_ids: list[str] | None = None,
    db: LocalDatabase | None = None,
) -> int:
    """Export accounts to a CSV file (metadata only). Returns the number of rows written."""
    accounts = _load_accounts(owner_user_id, account_ids, db)
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)

    with open(path, "w", newline="", encoding="utf-8-sig") as f:
        writer = csv.writer(f)
        writer.writerow(_META_HEADERS)
        for a in accounts:
            writer.writerow([
                a.external_id, a.username, a.email,
                a.country, a.status, a.proxy_label,
            ])

    return len(accounts)


# ---------------------------------------------------------------------------
# Encrypted export (with secrets)
# ---------------------------------------------------------------------------

def export_encrypted(
    owner_user_id: str,
    output_path: str | Path,
    encryption_password: str,
    account_ids: list[str] | None = None,
    db: LocalDatabase | None = None,
) -> int:
    """
    Export accounts including secrets to an encrypted file.
    Uses Fernet symmetric encryption derived from the user-provided password.
    Returns the number of rows exported.
    """
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    accounts = _load_accounts(owner_user_id, account_ids, db)
    _populate_secrets(owner_user_id, accounts)

    # Build CSV in memory
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(_SECRET_HEADERS)
    for a in accounts:
        writer.writerow([
            a.external_id, a.username, a.email, a.country,
            a.status, a.proxy_label,
            a.password, a.two_fa, a.cookie, a.passmail, a.oauth2,
        ])
    csv_bytes = buf.getvalue().encode("utf-8")

    # Derive key from password
    salt = os.urandom(16)
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=480_000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(encryption_password.encode("utf-8")))
    fernet = Fernet(key)
    encrypted = fernet.encrypt(csv_bytes)

    # Write: 16-byte salt + encrypted payload
    path = Path(output_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as f:
        f.write(salt)
        f.write(encrypted)

    return len(accounts)


def decrypt_exported_file(file_path: str | Path, password: str) -> str:
    """Decrypt an exported file and return the CSV text. For testing/verification."""
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

    data = Path(file_path).read_bytes()
    salt = data[:16]
    encrypted = data[16:]

    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=32,
        salt=salt,
        iterations=480_000,
    )
    key = base64.urlsafe_b64encode(kdf.derive(password.encode("utf-8")))
    fernet = Fernet(key)
    return fernet.decrypt(encrypted).decode("utf-8")
