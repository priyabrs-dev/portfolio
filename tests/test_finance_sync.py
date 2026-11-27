import os
import stat
from datetime import UTC, datetime, timedelta

import pytest

from hub.finance_sync import token_store
from hub.finance_sync.gmail import GmailClient, GmailError
from hub.finance_sync.sync import FIRST_RUN_LOOKBACK, OVERLAP, build_query, run_sync
from hub.services.finance import db, queries

from . import finance_helpers as fx

NOW = datetime(2026, 10, 21, tzinfo=UTC)


class FakeGmail:
    def __init__(self, messages, fail_with=None):
        self.messages = {m.gmail_id: m for m in messages}
        self.queries: list[str] = []
        self.fetched: list[str] = []
        self.fail_with = fail_with

    def list_ids(self, query):
        self.queries.append(query)
        if self.fail_with:
            raise self.fail_with
        return iter(self.messages)

    def get(self, msg_id):
        self.fetched.append(msg_id)
        return self.messages[msg_id]


class Expired(Exception):
    pass


@pytest.fixture
def conn(tmp_path):
    with db.connect(tmp_path / "finance.db", create=True) as c:
        db.migrate(c)
        yield c


def inbox():
    return [
        fx.message(fx.UPI_DEBIT, gmail_id="a"),
        fx.message(fx.SALARY, gmail_id="b"),
        fx.message(fx.OTP_MAIL, gmail_id="c"),
        fx.message(fx.NEWSLETTER, gmail_id="d"),
    ]


def test_first_run_counts_and_lookback(conn):
    gmail = FakeGmail(inbox())
    result = run_sync(conn, gmail, now=NOW)
    assert (result.status, result.fetched, result.parsed, result.skipped, result.failed) == (
        "partial", 4, 2, 1, 1,
    )
    after = int((NOW - FIRST_RUN_LOOKBACK).timestamp())
    assert gmail.queries == [
        f"from:(alerts@hdfcbank.bank.in OR alerts@hdfcbank.net) after:{after}"
    ]
    assert queries.last_run(conn)["status"] == "partial"


def test_second_run_skips_seen_and_uses_overlap(conn):
    run_sync(conn, FakeGmail(inbox()), now=NOW)
    first_start = datetime.strptime(db.last_successful_start(conn), "%Y-%m-%dT%H:%M:%SZ")
    gmail = FakeGmail(inbox())
    result = run_sync(conn, gmail, now=NOW + timedelta(hours=4))
    assert gmail.fetched == [] and result.status == "ok"
    expected = int((first_start.replace(tzinfo=UTC) - OVERLAP).timestamp())
    assert gmail.queries[0].endswith(f"after:{expected}")


def test_retry_unparsed_refetches_failures_only(conn):
    run_sync(conn, FakeGmail(inbox()), now=NOW)
    gmail = FakeGmail(inbox())
    run_sync(conn, gmail, now=NOW, retry_unparsed=True)
    assert gmail.fetched == ["d"]


def test_since_overrides_window(conn):
    gmail = FakeGmail([])
    since = datetime(2026, 1, 1, tzinfo=UTC)
    run_sync(conn, gmail, since=since, now=NOW)
    assert gmail.queries[0].endswith(f"after:{int(since.timestamp())}")


def test_auth_failure_recorded(conn):
    result = run_sync(conn, FakeGmail([], fail_with=Expired()), now=NOW, auth_errors=(Expired,))
    assert result.status == "auth_failed"
    assert queries.last_run(conn)["status"] == "auth_failed"
    assert db.last_successful_start(conn) is None


def test_unexpected_error_hides_message(conn):
    result = run_sync(conn, FakeGmail([], fail_with=ValueError("secret body text")), now=NOW)
    assert result.status == "error"
    assert "secret" not in (queries.last_run(conn)["error"] or "")


def test_build_query():
    q = build_query(("a@x", "b@y"), datetime(2026, 1, 1, tzinfo=UTC))
    assert q == "from:(a@x OR b@y) after:1767225600"


# ---------------------------------------------------------------- gmail client


class Resp:
    def __init__(self, status, data=None):
        self.status_code = status
        self._data = data or {}

    def json(self):
        return self._data


class FakeSession:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, timeout=None):
        self.calls.append((url, dict(params or {})))
        return self.responses.pop(0)


def test_client_paginates_and_retries():
    session = FakeSession(
        [
            Resp(503),
            Resp(200, {"messages": [{"id": "1"}], "nextPageToken": "p2"}),
            Resp(200, {"messages": [{"id": "2"}]}),
        ]
    )
    sleeps = []
    client = GmailClient(session, sleep=sleeps.append)
    assert list(client.list_ids("q")) == ["1", "2"]
    assert len(sleeps) == 1
    assert session.calls[-1][1]["pageToken"] == "p2"


def test_client_raises_status_only():
    client = GmailClient(FakeSession([Resp(403, {"error": "body"})]), sleep=lambda s: None)
    with pytest.raises(GmailError) as exc:
        list(client.list_ids("q"))
    assert exc.value.status == 403 and "body" not in str(exc.value)


def test_client_get_builds_raw_message():
    payload = {"headers": [{"name": "From", "value": fx.SENDER}], "mimeType": "text/plain"}
    session = FakeSession([Resp(200, {"id": "x", "internalDate": "1700000000000",
                                      "payload": payload})])
    raw = GmailClient(session).get("x")
    assert raw.gmail_id == "x" and raw.internal_date_ms == 1700000000000
    assert raw.header("from") == fx.SENDER
    assert session.calls[0][1] == {"format": "full"}


# ---------------------------------------------------------------- token store


def test_token_roundtrip_is_encrypted_and_private(tmp_path):
    key = token_store.generate_key()
    path = tmp_path / "secrets" / "token.enc"
    info = {"refresh_token": "r-123", "client_id": "c", "client_secret": "s",
            "token_uri": "https://oauth2.googleapis.com/token"}
    token_store.save(path, info, key)
    assert b"r-123" not in path.read_bytes()
    assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
    assert token_store.load(path, key) == info
    creds = token_store.credentials(path, key)
    assert creds.scopes == [token_store.SCOPE]


def test_token_errors(tmp_path):
    key = token_store.generate_key()
    path = tmp_path / "token.enc"
    with pytest.raises(token_store.TokenError, match="not found"):
        token_store.load(path, key)
    token_store.save(path, {"refresh_token": "r"}, key)
    with pytest.raises(token_store.TokenError, match="decrypted"):
        token_store.load(path, token_store.generate_key())
    with pytest.raises(token_store.TokenError, match="not set"):
        token_store.load(path, "")
    token_store.save(path, {"client_id": "c"}, key)
    with pytest.raises(token_store.TokenError, match="refresh_token"):
        token_store.load(path, key)


def test_throttling_403_is_retried_but_other_403_is_not():
    limited = {"error": {"errors": [{"reason": "userRateLimitExceeded"}]}}
    sleeps = []
    ok = Resp(200, {"messages": [{"id": "1"}]})
    client = GmailClient(FakeSession([Resp(403, limited), ok]), sleep=sleeps.append)
    assert list(client.list_ids("q")) == ["1"]
    assert len(sleeps) == 1

    denied = {"error": {"errors": [{"reason": "insufficientPermissions"}], "message": "secret"}}
    client = GmailClient(FakeSession([Resp(403, denied)]), sleep=sleeps.append)
    with pytest.raises(GmailError) as exc:
        list(client.list_ids("q"))
    assert exc.value.reason == "insufficientPermissions" and "secret" not in str(exc.value)
    assert len(sleeps) == 1
