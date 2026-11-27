"""One sync run: query Gmail incrementally, process new alerts, record everything."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from ..services.finance import db
from ..services.finance.parsers import PARSERS, all_senders
from ..services.finance.pipeline import process

OVERLAP = timedelta(days=3)  # re-scan a little; already-seen ids are skipped cheaply
FIRST_RUN_LOOKBACK = timedelta(days=90)


@dataclass
class RunResult:
    status: str
    fetched: int = 0
    parsed: int = 0
    skipped: int = 0
    failed: int = 0
    error: str | None = None


def build_query(senders: tuple[str, ...], after: datetime) -> str:
    who = " OR ".join(senders)
    return f"from:({who}) after:{int(after.timestamp())}"


def query_start(conn: sqlite3.Connection, since: datetime | None, now: datetime) -> datetime:
    if since is not None:
        return since
    last = db.last_successful_start(conn)
    if last is None:
        return now - FIRST_RUN_LOOKBACK
    return datetime.strptime(last, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC) - OVERLAP


def run_sync(
    conn: sqlite3.Connection,
    client,
    *,
    since: datetime | None = None,
    retry_unparsed: bool = False,
    now: datetime | None = None,
    auth_errors: tuple[type[BaseException], ...] = (),
) -> RunResult:
    """`client` needs `list_ids(query)` and `get(id)`. `auth_errors` are exception types
    that mean the token is expired or revoked (google.auth RefreshError in production)."""
    now = now or datetime.now(UTC)
    after = query_start(conn, since, now)
    run_id = db.start_run(conn, after.strftime("%Y-%m-%dT%H:%M:%SZ"))
    result = RunResult(status="ok")
    try:
        ids = list(client.list_ids(build_query(all_senders(PARSERS), after)))
        todo = [i for i in ids if i not in db.seen_ids(conn, ids, retry_unparsed=retry_unparsed)]
        rules = db.load_rules(conn)
        cat_ids = db.category_ids(conn)
        for msg_id in todo:
            outcome = process(client.get(msg_id), rules, PARSERS)
            db.record_outcome(conn, outcome, cat_ids)
            result.fetched += 1
            if outcome.status == "parsed":
                result.parsed += 1
            elif outcome.status in ("skipped_otp", "skipped_unauth", "skipped_info"):
                result.skipped += 1
            else:
                result.failed += 1
        if result.failed:
            result.status = "partial"
    except auth_errors:
        result.status, result.error = "auth_failed", "Gmail authorization expired or revoked"
    except Exception as exc:  # noqa: BLE001 - recorded, then the CLI exits non-zero
        result.status, result.error = "error", f"{type(exc).__name__}: {_safe(exc)}"
    db.finish_run(
        conn,
        run_id,
        result.status,
        fetched=result.fetched,
        parsed=result.parsed,
        skipped=result.skipped,
        failed=result.failed,
        error=result.error,
    )
    return result


def _safe(exc: Exception) -> str:
    """Only our own exceptions have messages known to be content-free."""
    from .gmail import GmailError
    from .token_store import TokenError

    return str(exc)[:200] if isinstance(exc, GmailError | TokenError) else "see job logs"
