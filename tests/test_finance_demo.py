import tempfile
from datetime import date

import dash
import pytest
from dash import dcc

from hub.dash_tools.finance import views
from hub.dash_tools.finance.callbacks import register_callbacks
from hub.services.finance import db, demo_data, queries

from .conftest import TOOLS_TOML

DEMO_TOOL = """
[[tool]]
slug = "finance-demo"
title = "Money demo"
kind = "dash"
visibility = "public"
"""
PREFIX = "/tools/finance-demo/"
TODAY = date(2026, 12, 22)


@pytest.fixture(autouse=True)
def isolated_tmp(tmp_path, monkeypatch):
    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    return tmp_path


@pytest.fixture
def demo_db(isolated_tmp):
    return demo_data.ensure_demo_db(TODAY)


@pytest.fixture
def demo_client(make_app, tools_file, tmp_path):
    tools_file.write_text(TOOLS_TOML + DEMO_TOOL)
    app = make_app(FINANCE_DATA_DIR=str(tmp_path / "real-finance"))
    return app, app.test_client()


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


def test_demo_db_is_current_synthetic_and_reused(demo_db, isolated_tmp):
    assert demo_data.ensure_demo_db(TODAY) == demo_db
    assert not list(isolated_tmp.glob("*.tmp"))
    with db.connect(demo_db) as conn:
        assert db.schema_version(conn) == db.SCHEMA_VERSION
        assert queries.months_available(conn) == ["2026-12", "2026-11", "2026-10", "2026-09"]
        latest = conn.execute("SELECT max(txn_date) FROM transactions").fetchone()[0]
        assert latest <= TODAY.isoformat()
        accounts = {r[0] for r in conn.execute("SELECT DISTINCT account_last4 FROM transactions")}
        assert accounts == {demo_data.ACCOUNT, demo_data.CARD}
        assert {r[0] for r in conn.execute("SELECT DISTINCT source_bank FROM transactions")} == {
            "DEMO"
        }
        assert queries.labels(conn) == ["Home", "Weekend trip"]
        summary = queries.month_summary(conn, "2026-11")
        assert summary.income_minor > summary.spend_minor > 0


def test_demo_page_is_public_with_disclaimer_and_no_real_db(demo_client, tmp_path):
    _app, client = demo_client
    assert client.get(PREFIX).status_code == 200
    layout = client.get(PREFIX + "_dash-layout").get_data(as_text=True)
    assert "For display only." in layout
    resp = client.post(PREFIX + "_dash-update-component", json=meta_request())
    assert resp.status_code == 200
    out = resp.get_json()["response"]
    assert out["fin-month"]["value"] == date.today().strftime("%Y-%m")
    assert out["fin-status"]["children"] == []
    assert not (tmp_path / "real-finance").exists()


def test_demo_registers_no_write_callbacks():
    app = dash.Dash(__name__)
    register_callbacks(app, demo=True)
    keys = " ".join(app.callback_map)
    assert "fin-ledger" in keys
    for write_output in (
        "fin-newcat-msg", "fin-add-msg", "fin-review-state", "fin-version", "fin-sync-state",
    ):
        assert write_output not in keys


def test_read_only_ledger_has_no_inputs(demo_db):
    with db.connect(demo_db) as conn:
        rows, _ = queries.ledger(conn, "2026-11", 0, 5)
        body = views.ledger_rows(rows, queries.categories(conn), editable=False)
    cells = [cell for row in body for cell in row.children]
    assert not any(isinstance(cell.children, (dcc.Dropdown, dcc.Input)) for cell in cells)
