from datetime import UTC, datetime, timedelta

import dash

from hub.dash_tools.finance.callbacks import register_callbacks
from hub.services.finance import sync_request

ASKED = "2026-12-23T10:00:00Z"
T0 = datetime(2026, 12, 23, 10, 0, tzinfo=UTC)


def test_request_creates_private_marker_and_is_idempotent(tmp_path):
    assert not sync_request.pending(tmp_path)
    sync_request.request(tmp_path)
    sync_request.request(tmp_path)
    marker = tmp_path / sync_request.FILENAME
    assert sync_request.pending(tmp_path)
    assert marker.stat().st_mode & 0o777 == 0o600


def test_outcome_only_counts_runs_started_after_the_request():
    old = {"started_at": "2026-12-23T09:00:00Z", "status": "ok"}
    assert sync_request.outcome(old, ASKED, now=T0 + timedelta(seconds=10)) == "waiting"
    assert sync_request.outcome(None, ASKED, now=T0 + timedelta(seconds=10)) == "waiting"
    running = {"started_at": "2026-12-23T10:00:30Z", "status": "running"}
    assert sync_request.outcome(running, ASKED, now=T0) == "running"
    for status in ("ok", "partial", "auth_failed", "error"):
        run = {"started_at": "2026-12-23T10:00:30Z", "status": status}
        assert sync_request.outcome(run, ASKED, now=T0) == "done"


def test_outcome_gives_up_when_nothing_picks_the_request_up():
    late = T0 + timedelta(seconds=sync_request.GIVE_UP_AFTER_SECONDS + 1)
    assert sync_request.outcome(None, ASKED, now=late) == "stuck"


def test_private_dashboard_registers_sync_callback():
    app = dash.Dash(__name__)
    register_callbacks(app)
    assert "fin-sync-state" in " ".join(app.callback_map)
