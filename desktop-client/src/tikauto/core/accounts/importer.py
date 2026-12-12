"""Bulk account importer with column mapping, preview, duplicate detection and quota check."""
from __future__ import annotations

import csv
import io
import re
import uuid
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Sequence

from tikauto.infrastructure.database import LocalDatabase, get_database
from tikauto.infrastructure.secret_store import store_secret, delete_secret


# ---------------------------------------------------------------------------
# Column definitions
# ---------------------------------------------------------------------------

class ColumnKind(str, Enum):
    UID = "UID"
    PASS = "PASS"
    TWO_FA = "2FA"
    COOKIE = "COOKIE"
    EMAIL = "EMAIL"
    PASSMAIL = "PASSMAIL"
    PROXY = "PROXY"
    OAUTH2 = "OAUTH2"
    USERNAME = "USERNAME"
    COUNTRY = "COUNTRY"
    IGNORE = "IGNORE"


# Fields that must be stored in Windows Credential Manager
SECRET_KINDS: frozenset[ColumnKind] = frozenset({
    ColumnKind.PASS,
    ColumnKind.TWO_FA,
    ColumnKind.COOKIE,
    ColumnKind.PASSMAIL,
    ColumnKind.OAUTH2,
})

# Default column order when no mapping is provided
DEFAULT_MAPPING: tuple[ColumnKind, ...] = (
    ColumnKind.UID,
    ColumnKind.PASS,
    ColumnKind.TWO_FA,
    ColumnKind.COOKIE,
    ColumnKind.EMAIL,
    ColumnKind.PASSMAIL,
    ColumnKind.PROXY,
)

# Header synonyms for auto-detection
_HEADER_MAP: dict[str, ColumnKind] = {
    "uid": ColumnKind.UID,
    "id": ColumnKind.UID,
    "external_id": ColumnKind.UID,
    "tiktok_id": ColumnKind.UID,
    "pass": ColumnKind.PASS,
    "password": ColumnKind.PASS,
    "2fa": ColumnKind.TWO_FA,
    "totp": ColumnKind.TWO_FA,
    "secret_2fa": ColumnKind.TWO_FA,
    "cookie": ColumnKind.COOKIE,
    "cookies": ColumnKind.COOKIE,
    "email": ColumnKind.EMAIL,
    "mail": ColumnKind.EMAIL,
    "passmail": ColumnKind.PASSMAIL,
    "email_pass": ColumnKind.PASSMAIL,
    "emailpass": ColumnKind.PASSMAIL,
    "proxy": ColumnKind.PROXY,
    "oauth2": ColumnKind.OAUTH2,
    "oauth": ColumnKind.OAUTH2,
    "username": ColumnKind.USERNAME,
    "name": ColumnKind.USERNAME,
    "display_name": ColumnKind.USERNAME,
    "country": ColumnKind.COUNTRY,
}


# ---------------------------------------------------------------------------
# Data structures
# ---------------------------------------------------------------------------

class RowStatus(str, Enum):
    OK = "ok"
    DUPLICATE = "duplicate"
    FORMAT_ERROR = "format_error"
    AMBIGUOUS = "ambiguous"


@dataclass
class PreviewRow:
    """A single parsed row ready for user review."""
    line_number: int
    raw_text: str
    status: RowStatus
    status_detail: str = ""
    values: dict[ColumnKind, str] = field(default_factory=dict)

    @property
    def external_id(self) -> str:
        return self.values.get(ColumnKind.UID, "")


@dataclass
class ImportPreview:
    """The complete result of parsing import data."""
    rows: list[PreviewRow]
    detected_separator: str
    column_mapping: list[ColumnKind]
    has_header: bool
    total_ok: int = 0
    total_duplicate: int = 0
    total_error: int = 0
    total_ambiguous: int = 0

    @property
    def importable_rows(self) -> list[PreviewRow]:
        return [r for r in self.rows if r.status == RowStatus.OK]


@dataclass
class ImportResult:
    """Final result after committing an import batch."""
    imported_count: int = 0
    skipped_count: int = 0
    errors: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------
# Separator detection
# ---------------------------------------------------------------------------

_SEPARATORS = ["|", "\t", ",", ";", " "]


def _detect_separator(lines: list[str]) -> str:
    """Pick the separator that produces the most consistent non-trivial split."""
    best_sep = "|"
    best_score = -1
    sample = lines[:min(20, len(lines))]
    for sep in _SEPARATORS:
        counts = [line.count(sep) for line in sample if line.strip()]
        if not counts or max(counts) == 0:
            continue
        # Score = number of lines with the same column count * that count
        from collections import Counter
        freq = Counter(counts)
        most_common_count, most_common_freq = freq.most_common(1)[0]
        score = most_common_freq * most_common_count
        if score > best_score:
            best_score = score
            best_sep = sep
    return best_sep


def _detect_header(first_line: str, separator: str) -> tuple[bool, list[ColumnKind]]:
    """Check if the first line looks like a header; return (is_header, mapping)."""
    parts = [p.strip().lower() for p in first_line.split(separator)]
    mapped: list[ColumnKind] = []
    matches = 0
    for part in parts:
        kind = _HEADER_MAP.get(part)
        if kind:
            mapped.append(kind)
            matches += 1
        else:
            mapped.append(ColumnKind.IGNORE)
    # Consider it a header if at least half the columns match known names
    is_header = matches >= max(1, len(parts) // 2)
    return is_header, mapped


# ---------------------------------------------------------------------------
# Parsing
# ---------------------------------------------------------------------------

def parse_text(
    text: str,
    owner_user_id: str,
    column_mapping: list[ColumnKind] | None = None,
    separator: str | None = None,
    db: LocalDatabase | None = None,
) -> ImportPreview:
    """Parse raw text into an ImportPreview with duplicate detection against SQLite."""
    database = db or get_database()
    lines = text.splitlines()
    # Strip blank lines for detection, but preserve line numbers
    non_blank = [(i + 1, line) for i, line in enumerate(lines) if line.strip()]
    if not non_blank:
        return ImportPreview(
            rows=[], detected_separator="|", column_mapping=list(DEFAULT_MAPPING),
            has_header=False,
        )

    raw_lines = [line for _, line in non_blank]
    detected_sep = separator or _detect_separator(raw_lines)

    # Detect header if no mapping is supplied
    has_header = False
    if column_mapping is None:
        has_header, header_mapping = _detect_header(raw_lines[0], detected_sep)
        if has_header and ColumnKind.UID in header_mapping:
            column_mapping = header_mapping
        else:
            has_header = False
            column_mapping = list(DEFAULT_MAPPING)

    # Gather existing external_ids for this owner
    existing_ids: set[str] = set()
    try:
        conn = database.connect()
        try:
            cursor = conn.execute(
                "SELECT external_id FROM managed_accounts WHERE owner_user_id = ?",
                (owner_user_id,),
            )
            existing_ids = {row[0] for row in cursor.fetchall()}
        finally:
            conn.close()
    except Exception:
        pass  # If DB not available, skip duplicate detection from DB

    # Track duplicates within the import batch itself
    seen_in_batch: dict[str, int] = {}

    rows: list[PreviewRow] = []
    start_idx = 1 if has_header else 0

    for idx in range(start_idx, len(non_blank)):
        line_no, raw = non_blank[idx]
        parts = raw.split(detected_sep)
        values: dict[ColumnKind, str] = {}
        status = RowStatus.OK
        status_detail = ""

        # Map columns
        for col_idx, part in enumerate(parts):
            part = part.strip()
            if col_idx < len(column_mapping):
                kind = column_mapping[col_idx]
                if kind != ColumnKind.IGNORE and part:
                    values[kind] = part
            # Extra columns beyond the mapping are silently ignored

        # Validate: UID is required
        uid = values.get(ColumnKind.UID, "").strip()
        if not uid:
            status = RowStatus.FORMAT_ERROR
            status_detail = "Thiếu UID (cột đầu tiên)"
        else:
            # Check ambiguity: too few columns might mean wrong separator
            if len(parts) == 1 and len(column_mapping) > 1:
                status = RowStatus.AMBIGUOUS
                status_detail = "Chỉ có 1 cột — kiểm tra ký tự phân cách"
            # Check duplicates within batch
            elif uid in seen_in_batch:
                status = RowStatus.DUPLICATE
                status_detail = f"Trùng UID với dòng {seen_in_batch[uid]}"
            # Check duplicates against existing DB
            elif uid in existing_ids:
                status = RowStatus.DUPLICATE
                status_detail = "UID đã tồn tại trong cơ sở dữ liệu"

        if status == RowStatus.OK and uid:
            seen_in_batch[uid] = line_no

        rows.append(PreviewRow(
            line_number=line_no,
            raw_text=raw,
            status=status,
            status_detail=status_detail,
            values=values,
        ))

    total_ok = sum(1 for r in rows if r.status == RowStatus.OK)
    total_dup = sum(1 for r in rows if r.status == RowStatus.DUPLICATE)
    total_err = sum(1 for r in rows if r.status == RowStatus.FORMAT_ERROR)
    total_amb = sum(1 for r in rows if r.status == RowStatus.AMBIGUOUS)

    return ImportPreview(
        rows=rows,
        detected_separator=detected_sep,
        column_mapping=list(column_mapping),
        has_header=has_header,
        total_ok=total_ok,
        total_duplicate=total_dup,
        total_error=total_err,
        total_ambiguous=total_amb,
    )


def parse_file(
    file_path: str | Path,
    owner_user_id: str,
    column_mapping: list[ColumnKind] | None = None,
    separator: str | None = None,
    db: LocalDatabase | None = None,
) -> ImportPreview:
    """Parse a .txt or .csv file into an ImportPreview."""
    path = Path(file_path)
    suffix = path.suffix.lower()

    if suffix == ".csv":
        # Read via csv module to handle quoting properly
        with open(path, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            lines = ["|".join(row) for row in reader]
        return parse_text(
            "\n".join(lines),
            owner_user_id,
            column_mapping=column_mapping,
            separator="|",
            db=db,
        )
    else:
        text = path.read_text(encoding="utf-8-sig")
        return parse_text(
            text,
            owner_user_id,
            column_mapping=column_mapping,
            separator=separator,
            db=db,
        )


# ---------------------------------------------------------------------------
# Committing import
# ---------------------------------------------------------------------------

def _secret_ref_for_account(account_id: str) -> str:
    """Build a stable secret_ref key for a managed account."""
    return f"acct:{account_id}"


def _store_account_secrets(
    owner_user_id: str,
    secret_ref: str,
    values: dict[ColumnKind, str],
) -> None:
    """Persist sensitive fields to Windows Credential Manager."""
    kind_to_secret_key = {
        ColumnKind.PASS: "password",
        ColumnKind.TWO_FA: "2fa",
        ColumnKind.COOKIE: "cookie",
        ColumnKind.PASSMAIL: "passmail",
        ColumnKind.OAUTH2: "oauth2",
    }
    for col_kind, secret_key in kind_to_secret_key.items():
        value = values.get(col_kind, "").strip()
        if value:
            store_secret(owner_user_id, "account_secret", f"{secret_ref}:{secret_key}", value)


def _delete_account_secrets(owner_user_id: str, secret_ref: str) -> None:
    """Remove all secret fields for an account from Credential Manager."""
    for secret_key in ("password", "2fa", "cookie", "passmail", "oauth2"):
        delete_secret(owner_user_id, "account_secret", f"{secret_ref}:{secret_key}")


def commit_import(
    preview: ImportPreview,
    owner_user_id: str,
    max_accounts: int,
    db: LocalDatabase | None = None,
) -> ImportResult:
    """
    Write all OK rows from the preview to SQLite and secret_store.
    Enforces max_accounts quota within the transaction.
    """
    database = db or get_database()
    importable = preview.importable_rows
    if not importable:
        return ImportResult(skipped_count=len(preview.rows))

    result = ImportResult()
    stored_refs: list[str] = []  # For rollback on failure

    try:
        with database.transaction(owner_user_id) as txn:
            # Count existing accounts within transaction (locked)
            cursor = txn.execute(
                "SELECT COUNT(*) FROM managed_accounts WHERE owner_user_id = :owner_user_id",
                {"owner_user_id": owner_user_id},
            )
            current_count = cursor.fetchone()[0]

            available_slots = max(0, max_accounts - current_count)
            if available_slots == 0:
                result.errors.append(
                    f"Đã đạt giới hạn {max_accounts} tài khoản của gói cước hiện tại."
                )
                result.skipped_count = len(importable)
                return result

            # Import up to available_slots
            to_import = importable[:available_slots]

            for row in to_import:
                account_id = str(uuid.uuid4())
                secret_ref = _secret_ref_for_account(account_id)

                # Store secrets to Credential Manager first
                _store_account_secrets(owner_user_id, secret_ref, row.values)
                stored_refs.append(secret_ref)

                txn.execute(
                    """
                    INSERT INTO managed_accounts
                        (id, owner_user_id, external_id, username, email, country,
                         status, secret_ref)
                    VALUES
                        (:id, :owner_user_id, :external_id, :username, :email,
                         :country, :status, :secret_ref)
                    """,
                    {
                        "id": account_id,
                        "owner_user_id": owner_user_id,
                        "external_id": row.values.get(ColumnKind.UID, ""),
                        "username": row.values.get(ColumnKind.USERNAME, ""),
                        "email": row.values.get(ColumnKind.EMAIL, ""),
                        "country": row.values.get(ColumnKind.COUNTRY, ""),
                        "status": "imported",
                        "secret_ref": secret_ref,
                    },
                )
                result.imported_count += 1

            skipped_over_quota = len(importable) - len(to_import)
            result.skipped_count = (
                len(preview.rows) - len(importable) + skipped_over_quota
            )
            if skipped_over_quota > 0:
                result.errors.append(
                    f"Đã nhập {result.imported_count}/{len(importable)} tài khoản. "
                    f"Bỏ qua {skipped_over_quota} tài khoản do vượt giới hạn gói cước "
                    f"({max_accounts} tài khoản)."
                )

    except Exception as exc:
        # Rollback secrets on failure
        for ref in stored_refs:
            try:
                _delete_account_secrets(owner_user_id, ref)
            except Exception:
                pass
        result.errors.append(f"Lỗi khi nhập tài khoản: {exc}")
        result.imported_count = 0

    return result
