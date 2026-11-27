"""CLI: python -m hub.finance_sync {keygen,auth,migrate,sync,import-eml,backup}

Environment:
  FINANCE_DATA_DIR    directory holding finance.db (default: instance/finance)
  FINANCE_TOKEN_FILE  encrypted Gmail token (default: $FINANCE_DATA_DIR/token.enc)
  FINANCE_TOKEN_KEY   Fernet key for the token (sync job only; never in the hub's .env)
"""

from __future__ import annotations

import argparse
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

from ..services.finance import db
from . import token_store

ROOT = Path(__file__).resolve().parents[2]


def _data_dir() -> Path:
    return Path(os.environ.get("FINANCE_DATA_DIR") or ROOT / "instance" / "finance")


def _db_path() -> Path:
    return _data_dir() / "finance.db"


def _token_file() -> Path:
    return Path(os.environ.get("FINANCE_TOKEN_FILE") or _data_dir() / "token.enc")


def _key() -> str:
    return os.environ.get("FINANCE_TOKEN_KEY", "")


def cmd_keygen(_args) -> int:
    print(f"FINANCE_TOKEN_KEY={token_store.generate_key()}")
    return 0


def cmd_auth(args) -> int:
    """Laptop only: browser consent for gmail.readonly, then write the encrypted token."""
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("google-auth-oauthlib missing: run `make install` (dev dependency)", file=sys.stderr)
        return 2
    key = _key()
    token_store._fernet(key)  # fail before opening the browser
    flow = InstalledAppFlow.from_client_secrets_file(args.client_secrets, [token_store.SCOPE])
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    if set(creds.scopes or ()) != {token_store.SCOPE}:
        print(f"Unexpected scopes granted: {creds.scopes}", file=sys.stderr)
        return 1
    if not creds.refresh_token:
        print("No refresh token returned; revoke access and retry.", file=sys.stderr)
        return 1
    import json

    token_store.save(_token_file(), json.loads(creds.to_json()), key)
    print(f"Saved encrypted token to {_token_file()} (mode 600).")
    print("Copy it to the server's secrets/gmail/ directory; see docs/finance.md.")
    return 0


def cmd_migrate(_args) -> int:
    with db.connect(_db_path(), create=True) as conn:
        version = db.migrate(conn)
    print(f"finance.db at schema v{version}")
    return 0


def cmd_sync(args) -> int:
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import AuthorizedSession

    from .gmail import GmailClient
    from .sync import run_sync

    since = (
        datetime.strptime(args.since, "%Y-%m-%d").replace(tzinfo=UTC) if args.since else None
    )
    with db.connect(_db_path(), create=True) as conn:
        db.migrate(conn)
        try:
            creds = token_store.credentials(_token_file(), _key())
        except token_store.TokenError as exc:
            run_id = db.start_run(conn, None)
            db.finish_run(conn, run_id, "auth_failed", error=str(exc))
            print(f"auth_failed: {exc}", file=sys.stderr)
            return 3
        with AuthorizedSession(creds) as session:
            result = run_sync(
                conn,
                GmailClient(session),
                since=since,
                retry_unparsed=args.retry_unparsed,
                auth_errors=(RefreshError,),
            )
    print(
        f"{result.status}: fetched={result.fetched} parsed={result.parsed} "
        f"skipped={result.skipped} failed={result.failed}"
    )
    if result.error:
        print(result.error, file=sys.stderr)
    return {"ok": 0, "partial": 0, "auth_failed": 3}.get(result.status, 1)


def cmd_import_eml(args) -> int:
    """Load saved .eml files into the DB at FINANCE_DATA_DIR (use a PREVIEW dir: the rows
    get ids that differ from Gmail's, so mixing them with real syncs would double-count)."""
    from ..services.finance.eml import load_eml
    from ..services.finance.parsers import PARSERS
    from ..services.finance.pipeline import process

    files = sorted(Path(args.folder).glob("*.eml"))
    if not files:
        print(f"No .eml files in {args.folder}", file=sys.stderr)
        return 1
    counts: dict[str, int] = {}
    with db.connect(_db_path(), create=True) as conn:
        db.migrate(conn)
        rules, ids = db.load_rules(conn), db.category_ids(conn)
        run_id = db.start_run(conn, None)
        for path in files:
            outcome = process(load_eml(path), rules, PARSERS)
            db.record_outcome(conn, outcome, ids)
            counts[outcome.status] = counts.get(outcome.status, 0) + 1
        db.finish_run(conn, run_id, "ok", fetched=len(files), parsed=counts.get("parsed", 0))
    print(f"Imported {len(files)} files into {_db_path()}: {counts}")
    return 0


def cmd_backup(args) -> int:
    with db.connect(_db_path()) as conn:
        db.backup(conn, args.out)
    print(f"Backup written to {args.out}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m hub.finance_sync")
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("keygen", help="print a new FINANCE_TOKEN_KEY").set_defaults(fn=cmd_keygen)
    auth = sub.add_parser("auth", help="one-time Gmail consent (laptop only)")
    auth.add_argument("--client-secrets", required=True, help="OAuth Desktop client JSON")
    auth.set_defaults(fn=cmd_auth)
    sub.add_parser("migrate", help="create/upgrade finance.db").set_defaults(fn=cmd_migrate)
    sync = sub.add_parser("sync", help="fetch new alerts from Gmail")
    sync.add_argument("--since", help="backfill from YYYY-MM-DD instead of the last run")
    sync.add_argument(
        "--retry-unparsed", action="store_true", help="re-fetch alerts that failed to parse"
    )
    sync.set_defaults(fn=cmd_sync)
    imp = sub.add_parser("import-eml", help="preview: load saved .eml files (no Gmail)")
    imp.add_argument("folder")
    imp.set_defaults(fn=cmd_import_eml)
    backup = sub.add_parser("backup", help="consistent copy of finance.db")
    backup.add_argument("--out", required=True)
    backup.set_defaults(fn=cmd_backup)
    args = parser.parse_args(argv)
    return args.fn(args)


if __name__ == "__main__":
    sys.exit(main())
