import ast
import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from hub.dash_tools.finance import views
from hub.services.finance import db, queries
from hub.services.finance.pipeline import process

from . import finance_helpers as fx
from .conftest import PASSWORD, TOOLS_TOML

ROOT = Path(__file__).resolve().parent.parent
FINANCE_TOOL = """
[[tool]]
slug = "finance"
title = "Money"
kind = "dash"
visibility = "private"
"""
PREFIX = "/tools/finance/"
CALLBACK = PREFIX + "_dash-update-component"


@pytest.fixture
def data_dir(tmp_path):
    return tmp_path / "finance"


@pytest.fixture
def fin_app(make_app, tools_file, data_dir):
    tools_file.write_text(TOOLS_TOML + FINANCE_TOOL)
    return make_app(FINANCE_DATA_DIR=str(data_dir))


@pytest.fixture
def anon(fin_app):
    return fin_app.test_client()


@pytest.fixture
def owner(fin_app):
    client = fin_app.test_client()
    assert client.post("/login", data={"password": PASSWORD}).status_code == 302
    return client


@pytest.fixture
def seeded_db(data_dir):
    with db.connect(data_dir / "finance.db", create=True) as conn:
        db.migrate(conn)
        rules, ids = db.load_rules(conn), db.category_ids(conn)
        for i, text in enumerate((fx.UPI_DEBIT, fx.SALARY, fx.CARD_SPEND, fx.NEWSLETTER)):
            db.record_outcome(conn, process(fx.message(text, gmail_id=f"g{i}"), rules), ids)
        run_id = db.start_run(conn, None)
        db.finish_run(conn, run_id, "ok", fetched=4, parsed=3)
    return data_dir / "finance.db"


def meta_request():
    return {
        "output": (
            "..fin-month.options...fin-month.value...fin-status.children"
            "...fin-add-cat.options.."
        ),
        "outputs": [
            {"id": "fin-month", "property": "options"},
            {"id": "fin-month", "property": "value"},
            {"id": "fin-status", "property": "children"},
            {"id": "fin-add-cat", "property": "options"},
        ],
        "inputs": [
            {"id": "fin-url", "property": "pathname", "value": PREFIX},
            {"id": "fin-meta", "property": "data", "value": 0},
        ],
        "changedPropIds": ["fin-url.pathname"],
        "state": [{"id": "fin-month", "property": "value", "value": None}],
    }


# ---------------------------------------------------------------- guards


def test_anonymous_page_redirects_and_callbacks_401(anon):
    resp = anon.get(PREFIX)
    assert resp.status_code == 302 and "/login" in resp.headers["Location"]
    assert anon.post(CALLBACK, json=meta_request()).status_code == 401
    assert anon.get(PREFIX + "_dash-layout").status_code == 401


def test_owner_page_is_private_and_uncached(owner):
    resp = owner.get(PREFIX)
    assert resp.status_code == 200
    assert resp.headers["Cache-Control"] == "no-store"
    assert resp.headers["X-Robots-Tag"] == "noindex, nofollow"
    assert owner.get(PREFIX + "_dash-layout").status_code == 200


def test_cross_origin_write_rejected(owner):
    evil = owner.post(CALLBACK, json=meta_request(), headers={"Origin": "https://evil.example"})
    assert evil.status_code == 403
    sibling = owner.post(CALLBACK, json=meta_request(), headers={"Sec-Fetch-Site": "same-site"})
    assert sibling.status_code == 403
    ok = owner.post(
        CALLBACK,
        json=meta_request(),
        headers={"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"},
    )
    assert ok.status_code == 200


def test_gallery_hides_finance_from_public(anon, owner):
    assert b"/tools/finance/" not in anon.get("/tools").data
    assert b"/tools/finance/" in owner.get("/tools").data


# ---------------------------------------------------------------- callbacks end to end


def test_meta_callback_without_db_shows_empty_state(owner):
    resp = owner.post(CALLBACK, json=meta_request())
    assert resp.status_code == 200
    body = resp.get_json()["response"]
    assert body["fin-month"]["options"] == []
    assert "No finance data yet" in json.dumps(body["fin-status"])


def test_meta_callback_with_data(owner, seeded_db):
    body = owner.post(CALLBACK, json=meta_request()).get_json()["response"]
    assert body["fin-month"]["value"] == "2026-10"
    assert body["fin-month"]["options"][0]["label"] == "Oct 2026"
    status = json.dumps(body["fin-status"])
    assert "not recognised" in status and "g3" in status  # newsletter flagged with a link


def test_web_app_never_creates_the_db(owner, data_dir):
    owner.post(CALLBACK, json=meta_request())
    assert not (data_dir / "finance.db").exists()


# ---------------------------------------------------------------- views


def test_summary_cards_and_ledger_render(seeded_db):
    with db.connect(seeded_db) as conn:
        cards = views.summary_cards(queries.month_summary(conn, "2026-10"))
        rows, _ = queries.ledger(conn, "2026-10")
        body = views.ledger_rows(rows, queries.categories(conn))
    text = json.dumps([c.to_plotly_json() for c in cards], default=str, ensure_ascii=False)
    assert "₹1,00,000" in text  # salary income, Indian grouping
    assert "Investments" in text and "Top category" not in text
    assert len(body) == 3


def test_status_panel_flags_stale_and_auth_failures():
    now = datetime(2026, 10, 21, tzinfo=UTC)
    old = (now - timedelta(days=3)).strftime("%Y-%m-%dT%H:%M:%SZ")
    run = {"status": "ok", "started_at": old, "finished_at": old, "parsed": 1, "skipped": 0,
           "error": None}
    assert "24 hours" in json.dumps(views.status_panel(run, [], now), default=str)
    run = {**run, "status": "auth_failed", "finished_at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert "auth-gmail" in json.dumps(views.status_panel(run, [], now), default=str)


def test_figures_handle_empty_data():
    assert views.donut([]).layout.annotations
    assert views.daily_bars([]).layout.annotations


# ---------------------------------------------------------------- isolation


def test_web_app_does_not_import_google_libraries(tmp_path):
    tools = tmp_path / "tools.toml"
    tools.write_text(FINANCE_TOOL)
    code = (
        "import sys; from hub import create_app; create_app('testing'); "
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in "
        "{'google', 'google_auth_oauthlib'} or m.startswith('hub.finance_sync')); "
        "print(','.join(bad))"
    )
    env = {**os.environ, "TOOLS_FILE": str(tools), "FINANCE_DATA_DIR": str(tmp_path)}
    out = subprocess.run(  # noqa: S603 - fixed interpreter and code
        [sys.executable, "-c", code], cwd=ROOT, env=env, capture_output=True, text=True,
        check=True,
    )
    assert out.stdout.strip() == ""


def test_finance_services_are_framework_free():
    banned = {"flask", "dash", "plotly", "google", "requests", "cryptography"}
    for path in (ROOT / "hub" / "services" / "finance").rglob("*.py"):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.level == 0:
                names = [node.module or ""]
            for name in names:
                assert name.split(".")[0] not in banned, f"{path.name} imports {name}"


# ---------------------------------------------------------------- label callback over HTTP


def test_label_callback_end_to_end(owner, seeded_db):
    deps = owner.get(PREFIX + "_dash-dependencies").get_json()
    dep = next(d for d in deps if any("fin-label" in i["id"] for i in d["inputs"]))
    output_id, prop = dep["output"].lstrip(".").split(".", 1)
    txn_id = 1
    trigger = f'{{"id":{txn_id},"type":"fin-label"}}.value'
    body = {
        "output": dep["output"],
        "outputs": {"id": output_id, "property": prop},
        "inputs": [[{"id": {"id": txn_id, "type": "fin-label"}, "property": "value",
                     "value": "Goa trip"}]],
        "changedPropIds": [trigger],
        "state": [
            {"id": "fin-apply-all", "property": "value", "value": []},
            {"id": "fin-version", "property": "data", "value": 0},
        ],
    }
    resp = owner.post(CALLBACK, json=body)
    assert resp.status_code == 200, resp.data
    assert resp.get_json()["response"]["fin-version"]["data"] == 1  # version bumped
    with db.connect(seeded_db) as conn:
        assert queries.labels(conn) == ["Goa trip"]
        row = conn.execute(
            "SELECT l.name FROM transactions t JOIN labels l ON l.id = t.label_id WHERE t.id = ?",
            (txn_id,),
        ).fetchone()
        assert row["name"] == "Goa trip"
    # Same value again (what a ledger re-render re-sends): nothing changes, no version bump.
    again = {**body, "state": [body["state"][0],
                               {"id": "fin-version", "property": "data", "value": 1}]}
    resp = owner.post(CALLBACK, json=again)
    payload = resp.get_json(silent=True) or {}
    assert "fin-version" not in payload.get("response", {}), payload
