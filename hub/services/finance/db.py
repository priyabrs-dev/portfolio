"""SQLite storage: connections, migrations and writes.

Concurrency model (2 Gunicorn workers x 4 threads + one sync job):
- open a connection per request/callback with `connect()`; never at import time
  (preload_app forks workers, and a shared connection would corrupt state)
- WAL journal: many readers, one writer; writers use short `BEGIN IMMEDIATE` blocks
- only the sync CLI runs `migrate()`; the web app checks `schema_version()` and shows an
  empty state instead of running DDL
"""

from __future__ import annotations

import os
import re
import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime
from pathlib import Path

from . import categorizer
from .categorizer import Rule
from .models import Outcome
from .money import to_minor


class DatabaseMissing(FileNotFoundError):
    pass


@contextmanager
def connect(path: str | Path, *, create: bool = False) -> Iterator[sqlite3.Connection]:
    db_path = Path(path)
    if create:
        db_path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    elif not db_path.exists():
        raise DatabaseMissing(str(db_path))
    old_umask = os.umask(0o077)  # new db/-wal/-shm files are owner-only
    try:
        conn = sqlite3.connect(db_path, timeout=5, isolation_level=None)
    finally:
        os.umask(old_umask)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA synchronous = NORMAL")
    try:
        yield conn
    finally:
        conn.close()


@contextmanager
def write_txn(conn: sqlite3.Connection) -> Iterator[sqlite3.Connection]:
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield conn
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    conn.execute("COMMIT")


def schema_version(conn: sqlite3.Connection) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]


def _now() -> str:
    return datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


# ---------------------------------------------------------------- migrations

_V1 = (
    """CREATE TABLE categories (
        id INTEGER PRIMARY KEY,
        name TEXT UNIQUE NOT NULL,
        kind TEXT NOT NULL CHECK (kind IN ('expense','income','transfer','investment')),
        sort INTEGER NOT NULL DEFAULT 0
    )""",
    """CREATE TABLE merchant_rules (
        id INTEGER PRIMARY KEY,
        pattern TEXT NOT NULL,
        match_type TEXT NOT NULL CHECK (match_type IN ('word','exact','vpa')),
        category_id INTEGER NOT NULL REFERENCES categories(id),
        priority INTEGER NOT NULL,
        source TEXT NOT NULL CHECK (source IN ('seed','user')),
        UNIQUE (pattern, match_type, source)
    )""",
    """CREATE TABLE transactions (
        id INTEGER PRIMARY KEY,
        gmail_id TEXT UNIQUE NOT NULL,
        source_bank TEXT NOT NULL,
        template TEXT NOT NULL,
        parser_version INTEGER NOT NULL,
        txn_date TEXT NOT NULL,
        txn_time TEXT,
        received_at TEXT NOT NULL,
        direction TEXT NOT NULL CHECK (direction IN ('debit','credit')),
        amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
        currency TEXT NOT NULL DEFAULT 'INR',
        instrument TEXT NOT NULL CHECK (instrument IN ('account','card')),
        account_last4 TEXT CHECK (account_last4 GLOB '[0-9][0-9][0-9][0-9]'),
        counterparty TEXT NOT NULL CHECK (length(counterparty) BETWEEN 1 AND 64),
        category_id INTEGER NOT NULL REFERENCES categories(id),
        override_category_id INTEGER REFERENCES categories(id),
        created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
    )""",
    "CREATE INDEX idx_transactions_date ON transactions(txn_date)",
    "CREATE INDEX idx_transactions_counterparty ON transactions(counterparty)",
    """CREATE TABLE ingest_log (
        gmail_id TEXT PRIMARY KEY,
        status TEXT NOT NULL CHECK (status IN
            ('parsed','skipped_otp','skipped_unauth','unparsed','error')),
        bank TEXT,
        reason TEXT,
        received_at TEXT NOT NULL,
        seen_at TEXT NOT NULL
    )""",
    "CREATE INDEX idx_ingest_status ON ingest_log(status, received_at)",
    """CREATE TABLE sync_runs (
        id INTEGER PRIMARY KEY,
        started_at TEXT NOT NULL,
        finished_at TEXT,
        status TEXT NOT NULL CHECK (status IN ('running','ok','partial','auth_failed','error')),
        query_after TEXT,
        fetched INTEGER NOT NULL DEFAULT 0,
        parsed INTEGER NOT NULL DEFAULT 0,
        skipped INTEGER NOT NULL DEFAULT 0,
        failed INTEGER NOT NULL DEFAULT 0,
        error TEXT
    )""",
    """CREATE TABLE month_reviews (
        month TEXT PRIMARY KEY CHECK (month GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]'),
        reviewed_at TEXT NOT NULL
    )""",
)

# v2: `skipped_info` ingest status (SQLite can't alter a CHECK, so rebuild ingest_log) and
# free-form labels, one per transaction, for ad-hoc grouping (e.g. "Goa trip").
_V2 = (
    "ALTER TABLE ingest_log RENAME TO ingest_log_v1",
    "DROP INDEX idx_ingest_status",
    """CREATE TABLE ingest_log (
        gmail_id TEXT PRIMARY KEY,
        status TEXT NOT NULL CHECK (status IN
            ('parsed','skipped_otp','skipped_unauth','skipped_info','unparsed','error')),
        bank TEXT,
        reason TEXT,
        received_at TEXT NOT NULL,
        seen_at TEXT NOT NULL
    )""",
    "INSERT INTO ingest_log SELECT * FROM ingest_log_v1",
    "DROP TABLE ingest_log_v1",
    "CREATE INDEX idx_ingest_status ON ingest_log(status, received_at)",
    """CREATE TABLE labels (
        id INTEGER PRIMARY KEY,
        name TEXT NOT NULL UNIQUE COLLATE NOCASE CHECK (length(name) BETWEEN 1 AND 30)
    )""",
    "ALTER TABLE transactions ADD COLUMN label_id INTEGER REFERENCES labels(id)",
    "CREATE INDEX idx_transactions_label ON transactions(label_id)",
)

MIGRATIONS: tuple[tuple[str, ...], ...] = (_V1, _V2)
SCHEMA_VERSION = len(MIGRATIONS)


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending migrations, then refresh seed categories/rules. Idempotent."""
    conn.execute("PRAGMA journal_mode = WAL")  # persistent; must run outside a transaction
    current = schema_version(conn)
    if current > len(MIGRATIONS):
        raise RuntimeError(f"database schema v{current} is newer than this code")
    for version in range(current + 1, len(MIGRATIONS) + 1):
        with write_txn(conn):
            for statement in MIGRATIONS[version - 1]:
                conn.execute(statement)
            conn.execute(f"PRAGMA user_version = {version:d}")
    refresh_seeds(conn)
    return schema_version(conn)


def refresh_seeds(conn: sqlite3.Connection) -> None:
    """Seed rules come from code; user rules and overrides are never touched."""
    with write_txn(conn):
        for sort, (name, kind) in enumerate(categorizer.SEED_CATEGORIES):
            conn.execute(
                "INSERT INTO categories (name, kind, sort) VALUES (?, ?, ?) "
                "ON CONFLICT(name) DO UPDATE SET kind = excluded.kind, sort = excluded.sort",
                (name, kind, sort),
            )
        conn.execute("DELETE FROM merchant_rules WHERE source = 'seed'")
        ids = category_ids(conn)
        conn.executemany(
            "INSERT INTO merchant_rules (pattern, match_type, category_id, priority, source) "
            "VALUES (?, ?, ?, ?, 'seed')",
            [
                (r.pattern, r.match_type, ids[r.category], r.priority)
                for r in categorizer.seed_rules()
            ],
        )


# ---------------------------------------------------------------- reads used by writers


def category_ids(conn: sqlite3.Connection) -> dict[str, int]:
    return {row["name"]: row["id"] for row in conn.execute("SELECT id, name FROM categories")}


def load_rules(conn: sqlite3.Connection) -> list[Rule]:
    rows = conn.execute(
        "SELECT r.pattern, r.match_type, c.name AS category, r.priority, r.source "
        "FROM merchant_rules r JOIN categories c ON c.id = r.category_id"
    )
    return categorizer.sort_rules([Rule(**dict(row)) for row in rows])


def seen_ids(conn: sqlite3.Connection, ids: list[str], *, retry_unparsed: bool) -> set[str]:
    """Message ids that need no further work."""
    if not ids:
        return set()
    retry = ("unparsed", "error") if retry_unparsed else ()
    seen: set[str] = set()
    for start in range(0, len(ids), 500):
        chunk = ids[start : start + 500]
        marks = ",".join("?" * len(chunk))
        rows = conn.execute(
            f"SELECT gmail_id, status FROM ingest_log WHERE gmail_id IN ({marks})",  # noqa: S608
            chunk,
        )
        seen |= {r["gmail_id"] for r in rows if r["status"] not in retry}
    return seen


# ---------------------------------------------------------------- writes


def record_outcome(conn: sqlite3.Connection, outcome: Outcome, ids: dict[str, int]) -> None:
    with write_txn(conn):
        conn.execute(
            "INSERT INTO ingest_log (gmail_id, status, bank, reason, received_at, seen_at) "
            "VALUES (?, ?, ?, ?, ?, ?) ON CONFLICT(gmail_id) DO UPDATE SET "
            "status = excluded.status, bank = excluded.bank, reason = excluded.reason, "
            "seen_at = excluded.seen_at",
            (
                outcome.gmail_id,
                outcome.status,
                outcome.bank,
                outcome.reason,
                outcome.received_at,
                _now(),
            ),
        )
        if outcome.status != "parsed" or outcome.txn is None:
            return
        # Alerts after the first in one mail get "<gmail_id>#<n>" so the UNIQUE key still
        # dedupes re-syncs; ingest_log keeps the plain message id.
        alerts = [(outcome.gmail_id, outcome.txn, outcome.category)]
        alerts += [
            (f"{outcome.gmail_id}#{n}", t, c) for n, (t, c) in enumerate(outcome.extra, start=1)
        ]
        for row_id, txn, category in alerts:
            _insert_txn(conn, outcome, row_id, txn, category, ids)


def _insert_txn(conn, outcome, row_id, txn, category, ids) -> None:
    conn.execute(
        "INSERT INTO transactions (gmail_id, source_bank, template, parser_version, "
        "txn_date, txn_time, received_at, direction, amount_minor, currency, instrument, "
        "account_last4, counterparty, category_id) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) ON CONFLICT(gmail_id) DO NOTHING",
        (
            row_id,
            outcome.bank,
            txn.template,
            outcome.parser_version,
            txn.txn_date,
            txn.txn_time,
            outcome.received_at,
            txn.direction,
            txn.amount_minor,
            txn.currency,
            txn.instrument,
            txn.account_last4,
            txn.counterparty,
            ids[category or categorizer.DEFAULT_DEBIT],
        ),
    )


def start_run(conn: sqlite3.Connection, query_after: str | None) -> int:
    with write_txn(conn):
        cur = conn.execute(
            "INSERT INTO sync_runs (started_at, status, query_after) VALUES (?, 'running', ?)",
            (_now(), query_after),
        )
    return int(cur.lastrowid)


def finish_run(
    conn: sqlite3.Connection,
    run_id: int,
    status: str,
    *,
    fetched: int = 0,
    parsed: int = 0,
    skipped: int = 0,
    failed: int = 0,
    error: str | None = None,
) -> None:
    with write_txn(conn):
        conn.execute(
            "UPDATE sync_runs SET finished_at = ?, status = ?, fetched = ?, parsed = ?, "
            "skipped = ?, failed = ?, error = ? WHERE id = ?",
            (_now(), status, fetched, parsed, skipped, failed, error, run_id),
        )


def last_successful_start(conn: sqlite3.Connection) -> str | None:
    row = conn.execute(
        "SELECT started_at FROM sync_runs WHERE status IN ('ok','partial') "
        "ORDER BY id DESC LIMIT 1"
    ).fetchone()
    return row["started_at"] if row else None


CATEGORY_KINDS = ("expense", "income", "investment", "transfer")


def add_category(conn: sqlite3.Connection, name: str, kind: str) -> str | None:
    """Create a user category. Returns None on success, else a short reason to show.

    Seeds are re-applied by name on every migrate, so a clash with any existing name
    (case-insensitive) is refused rather than merged.
    """
    name = " ".join((name or "").split())
    if not 1 <= len(name) <= 32:
        return "Name must be 1-32 characters."
    if kind not in CATEGORY_KINDS:
        return "Pick a kind."
    with write_txn(conn):
        taken = conn.execute(
            "SELECT 1 FROM categories WHERE name = ? COLLATE NOCASE", (name,)
        ).fetchone()
        if taken:
            return f"'{name}' already exists."
        conn.execute(
            "INSERT INTO categories (name, kind, sort) "
            "VALUES (?, ?, (SELECT COALESCE(MAX(sort), 0) + 1 FROM categories))",
            (name, kind),
        )
    return None


def add_manual(
    conn: sqlite3.Connection,
    *,
    date_text: str,
    amount_text: str,
    description: str,
    category_id: int | None,
    today: date,
) -> str | None:
    """Record an expense/income that no bank alert covers. None on success, else a reason.

    Stored as an ordinary transaction with template 'manual' (no schema change).
    """
    date_text = (date_text or "").strip()
    try:
        when = date.fromisoformat(date_text) if date_text else today
    except ValueError:
        return "Date must be YYYY-MM-DD."
    if when > today or when.year < 2000:
        return "Date can't be in the future or before 2000."
    amount_text = (amount_text or "").strip().removeprefix("₹").strip()
    amount = None
    if re.fullmatch(r"\d[\d,]*(\.\d{1,2})?", amount_text):
        amount = to_minor(amount_text)
    if amount is None:
        return "Enter a positive amount, e.g. 1250.50."
    description = " ".join((description or "").split())[:64]
    if not description:
        return "Add a short description."
    with write_txn(conn):
        row = conn.execute("SELECT kind FROM categories WHERE id = ?", (category_id,)).fetchone()
        if row is None:
            return "Pick a category."
        conn.execute(
            "INSERT INTO transactions (gmail_id, source_bank, template, parser_version, "
            "txn_date, received_at, direction, amount_minor, instrument, counterparty, "
            "category_id) VALUES (?, 'MANUAL', 'manual', 0, ?, ?, ?, ?, 'account', ?, ?)",
            (
                f"manual-{uuid.uuid4().hex}",
                when.isoformat(),
                _now(),
                "credit" if row["kind"] == "income" else "debit",
                amount,
                description,
                category_id,
            ),
        )
    return None


def delete_manual(conn: sqlite3.Connection, txn_id: int) -> bool:
    """Remove a hand-entered row. Rows that came from bank alerts are never deleted."""
    with write_txn(conn):
        cur = conn.execute(
            "DELETE FROM transactions WHERE id = ? AND template = 'manual'", (txn_id,)
        )
    return cur.rowcount > 0


def set_override(conn: sqlite3.Connection, txn_id: int, category_id: int) -> bool:
    """Set a manual category. Choosing the auto category clears the override.
    Returns True if anything changed."""
    with write_txn(conn):
        row = conn.execute(
            "SELECT category_id, override_category_id FROM transactions WHERE id = ?", (txn_id,)
        ).fetchone()
        if row is None:
            return False
        new = None if category_id == row["category_id"] else category_id
        if new == row["override_category_id"]:
            return False
        conn.execute(
            "UPDATE transactions SET override_category_id = ? WHERE id = ?", (new, txn_id)
        )
        return True


def apply_to_merchant(conn: sqlite3.Connection, txn_id: int, category_id: int) -> int:
    """Remember a user rule for this counterparty and recategorize its other rows.
    Returns the number of rows updated."""
    with write_txn(conn):
        row = conn.execute(
            "SELECT counterparty FROM transactions WHERE id = ?", (txn_id,)
        ).fetchone()
        if row is None:
            return 0
        pattern = categorizer.normalize_merchant(row["counterparty"])
        conn.execute(
            "INSERT INTO merchant_rules (pattern, match_type, category_id, priority, source) "
            "VALUES (?, 'exact', ?, ?, 'user') ON CONFLICT(pattern, match_type, source) "
            "DO UPDATE SET category_id = excluded.category_id",
            (pattern, category_id, categorizer.USER_PRIORITY),
        )
        cur = conn.execute(
            "UPDATE transactions SET category_id = ?, override_category_id = NULL "
            "WHERE counterparty = ?",
            (category_id, row["counterparty"]),
        )
        return cur.rowcount


def clean_label(name: str | None) -> str | None:
    """Trim, collapse whitespace, cap at 30 chars. Empty means 'no label'."""
    cleaned = " ".join((name or "").split())[:30].strip()
    return cleaned or None


def _prune_labels(conn: sqlite3.Connection) -> None:
    conn.execute(
        "DELETE FROM labels WHERE id NOT IN "
        "(SELECT label_id FROM transactions WHERE label_id IS NOT NULL)"
    )


def _label_id(conn: sqlite3.Connection, name: str | None) -> int | None:
    if name is None:
        return None
    conn.execute("INSERT INTO labels (name) VALUES (?) ON CONFLICT(name) DO NOTHING", (name,))
    return conn.execute("SELECT id FROM labels WHERE name = ?", (name,)).fetchone()["id"]


def set_label(conn: sqlite3.Connection, txn_id: int, name: str | None) -> bool:
    """Give one transaction a label (or clear it with an empty name).
    Label names are case-insensitive. Returns True if anything changed."""
    with write_txn(conn):
        row = conn.execute(
            "SELECT label_id FROM transactions WHERE id = ?", (txn_id,)
        ).fetchone()
        if row is None:
            return False
        new_id = _label_id(conn, clean_label(name))
        changed = new_id != row["label_id"]
        if changed:
            conn.execute("UPDATE transactions SET label_id = ? WHERE id = ?", (new_id, txn_id))
        _prune_labels(conn)
        return changed


def set_label_for_payee(conn: sqlite3.Connection, txn_id: int, name: str | None) -> int:
    """Apply a label to every existing transaction from the same payee.
    Returns the number of rows changed."""
    with write_txn(conn):
        row = conn.execute(
            "SELECT counterparty FROM transactions WHERE id = ?", (txn_id,)
        ).fetchone()
        if row is None:
            return 0
        new_id = _label_id(conn, clean_label(name))
        cur = conn.execute(
            "UPDATE transactions SET label_id = ? WHERE counterparty = ? "
            "AND label_id IS NOT ?",
            (new_id, row["counterparty"], new_id),
        )
        _prune_labels(conn)
        return cur.rowcount


def mark_month_reviewed(conn: sqlite3.Connection, month: str, reviewed: bool = True) -> None:
    with write_txn(conn):
        if reviewed:
            conn.execute(
                "INSERT INTO month_reviews (month, reviewed_at) VALUES (?, ?) "
                "ON CONFLICT(month) DO UPDATE SET reviewed_at = excluded.reviewed_at",
                (month, _now()),
            )
        else:
            conn.execute("DELETE FROM month_reviews WHERE month = ?", (month,))


def backup(conn: sqlite3.Connection, out_path: str | Path) -> None:
    """Consistent online copy (safe while WAL writers are active). Owner-only perms."""
    out = Path(out_path)
    out.unlink(missing_ok=True)
    old_umask = os.umask(0o077)
    try:
        target = sqlite3.connect(out)
    finally:
        os.umask(old_umask)
    try:
        conn.backup(target)
        target.execute("PRAGMA journal_mode = DELETE")  # single self-contained file
    finally:
        target.close()
