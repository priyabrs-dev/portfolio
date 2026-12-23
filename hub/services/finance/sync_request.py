"""Ask the host to run the Gmail sync without the web app ever touching Gmail.

The dashboard drops an empty marker file in the finance data dir. On the server, the
systemd path unit `deploy/systemd/finance-sync.path` sees it and starts
`finance-sync.service`, which deletes the marker and runs the `finance-sync` job. The web
app never gets the Gmail token or its key; all it can do is ask.
"""

from __future__ import annotations

import os
from datetime import UTC, datetime
from pathlib import Path

FILENAME = "sync-requested"
# With no path unit (e.g. `make dev` on the laptop) nothing ever picks the marker up.
GIVE_UP_AFTER_SECONDS = 300
_FMT = "%Y-%m-%dT%H:%M:%SZ"  # same format as sync_runs.started_at


def now_stamp(now: datetime | None = None) -> str:
    return (now or datetime.now(UTC)).strftime(_FMT)


def request(data_dir: str | Path) -> None:
    """Create the marker (idempotent: a second click while pending changes nothing)."""
    path = Path(data_dir) / FILENAME
    fd = os.open(path, os.O_WRONLY | os.O_CREAT, 0o600)
    os.close(fd)


def pending(data_dir: str | Path) -> bool:
    return (Path(data_dir) / FILENAME).exists()


def outcome(last_run, requested_at: str, now: datetime | None = None) -> str:
    """'done', 'running', 'waiting' or 'stuck' for a request made at `requested_at`.

    A run counts only if it started at or after the request, so an older finished run is
    never mistaken for the answer.
    """
    if last_run is not None and last_run["started_at"] >= requested_at:
        return "running" if last_run["status"] == "running" else "done"
    asked = datetime.strptime(requested_at, _FMT).replace(tzinfo=UTC)
    waited = ((now or datetime.now(UTC)) - asked).total_seconds()
    return "stuck" if waited > GIVE_UP_AFTER_SECONDS else "waiting"
