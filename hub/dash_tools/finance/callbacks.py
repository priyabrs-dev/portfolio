"""Callbacks: each opens its own short-lived SQLite connection (thread/fork safe).

Writes (category edits, month review, manual entries) bump `fin-version`, which re-renders
the summary, charts and ledger; writes that can change the month list or categories also
bump `fin-meta`. Nothing is cached in module scope.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime

import dash
from dash import ALL, Input, Output, State, ctx, html, no_update
from flask import current_app

from ...services.finance import db, demo_data, queries, sync_request
from ...services.finance.money import IST
from . import views

PAGE_SIZE = 25

# Column filter inputs, in LedgerFilter field order.
FILTER_IDS = tuple(
    f"fin-f-{name}" for name in ("day", "payee", "account", "min", "max", "category", "label")
)


def ledger_filter(values) -> queries.LedgerFilter:
    day, payee, account, low, high, category, label = values
    return queries.LedgerFilter(
        day=day or "",
        payee=payee or "",
        account=account or None,
        min_amount=low or "",
        max_amount=high or "",
        category_id=int(category) if category is not None else None,
        label=label or None,
    )


@contextmanager
def open_db(demo: bool = False) -> Iterator[sqlite3.Connection | None]:
    """Yields None when the DB is missing or on an unexpected schema version.

    demo=True reads the synthetic demo DB in the temp dir instead of the real one."""
    if demo:
        path = demo_data.ensure_demo_db(datetime.now(IST).date())
    else:
        path = current_app.config["FINANCE_DB_PATH"]
    try:
        with db.connect(path) as conn:
            yield conn if db.schema_version(conn) == db.SCHEMA_VERSION else None
    except db.DatabaseMissing:
        yield None


def tracked(demo: bool = False) -> queries.Accounts:
    if demo:
        return ()
    return queries.parse_accounts(current_app.config["FINANCE_ACCOUNTS"])


def register_callbacks(app: dash.Dash, *, demo: bool = False) -> None:
    @app.callback(
        Output("fin-month", "options"),
        Output("fin-month", "value"),
        Output("fin-status", "children"),
        Output("fin-add-cat", "options"),
        Input("fin-url", "pathname"),
        Input("fin-meta", "data"),
        State("fin-month", "value"),
    )
    def load_meta(_pathname, _meta, current):
        with open_db(demo) as conn:
            if conn is None:
                return [], None, [views.empty_state(
                    "No finance data yet. Run `make sync-finance` (see docs/finance.md)."
                )], []
            categories = [
                {"label": c["name"], "value": c["id"]} for c in queries.categories(conn)
            ]
            months = queries.months_available(conn, tracked(demo))
            month = current if current in months else (months[0] if months else None)
            status = [] if demo else views.status_panel(
                queries.last_run(conn), queries.unparsed(conn, month) if month else []
            )
        options = [{"label": views.month_label(m), "value": m} for m in months]
        # An unchanged month must not be re-sent: that would reset the ledger to page 1.
        return options, no_update if month == current else month, status, categories

    @app.callback(
        Output("fin-summary", "children"),
        Output("fin-donut", "figure"),
        Output("fin-daily", "figure"),
        Output("fin-mom", "figure"),
        Output("fin-donut-title", "children"),
        Output("fin-daily-title", "children"),
        Input("fin-month", "value"),
        Input("fin-version", "data"),
        Input("fin-group", "value"),
    )
    def update_month(month, _version, group):
        by = group if group in ("category", "label") else "category"
        noun = views.group_title(by)
        titles = (f"Spending and investments by {noun}", f"Daily outflow by {noun}")
        with open_db(demo) as conn:
            if conn is None or not month:
                empty = views.donut([])
                return [], empty, empty, empty, *titles
            accounts = tracked(demo)
            summary = queries.month_summary(conn, month, accounts)
            return (
                views.summary_cards(summary),
                views.donut(queries.by_group(conn, month, by, invested=True, accounts=accounts)),
                views.daily_bars(
                    queries.daily_grouped(conn, month, by, invested=True, accounts=accounts)
                ),
                views.month_bars(queries.month_over_month(conn, month, accounts=accounts)),
                *titles,
            )

    @app.callback(
        Output("fin-page", "data"),
        Input("fin-prev", "n_clicks"),
        Input("fin-next", "n_clicks"),
        Input("fin-month", "value"),
        *[Input(i, "value") for i in FILTER_IDS],
        State("fin-page", "data"),
        prevent_initial_call=True,
    )
    def change_page(_prev, _next, _month, *args):
        page = args[-1]
        if ctx.triggered_id == "fin-prev":
            return max((page or 0) - 1, 0)
        if ctx.triggered_id == "fin-next":
            return (page or 0) + 1
        return 0  # month or a filter changed

    @app.callback(
        *[Output(i, "value") for i in FILTER_IDS],
        Input("fin-f-clear", "n_clicks"),
        prevent_initial_call=True,
    )
    def clear_filters(_clicks):
        return "", "", None, "", "", None, None

    @app.callback(
        Output("fin-ledger", "children"),
        Output("fin-label-options", "children"),
        Output("fin-f-account", "options"),
        Output("fin-f-category", "options"),
        Output("fin-f-label", "options"),
        Output("fin-page-label", "children"),
        Output("fin-prev", "disabled"),
        Output("fin-next", "disabled"),
        Input("fin-month", "value"),
        Input("fin-page", "data"),
        Input("fin-version", "data"),
        *[Input(i, "value") for i in FILTER_IDS],
    )
    def update_ledger(month, page, _version, *values):
        filters = ledger_filter(values)
        filtered = filters != queries.LedgerFilter()
        with open_db(demo) as conn:
            if conn is None or not month:
                return views.ledger_rows([], []), [], [], [], [], "", True, True
            accounts = tracked(demo)
            total = queries.ledger(conn, month, 0, 1, accounts, filters)[1]
            pages = max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1)
            page = min(max(page or 0, 0), pages - 1)
            rows, _ = queries.ledger(conn, month, page, PAGE_SIZE, accounts, filters)
            categories = queries.categories(conn)
            names = queries.labels(conn)
            account_options = [
                {"label": "Manual", "value": queries.MANUAL_ACCOUNT}
                if r["manual"]
                else {
                    "label": views.account_label(r["instrument"], r["account_last4"]),
                    "value": r["account_last4"],
                }
                for r in queries.ledger_accounts(conn, month, accounts)
                if r["manual"] or r["account_last4"]
            ]
            # A card and an account could share an ending: keep one option per value.
            account_options = list({o["value"]: o for o in account_options}.values())
            empty = "match these filters" if filtered else "this month"
            body = views.ledger_rows(
                rows, categories, f"No transactions {empty}.", editable=not demo
            )
        label = f"Page {page + 1} of {pages} · {total} transactions"
        return (
            body,
            [html.Option(value=name) for name in names],
            account_options,
            [{"label": c["name"], "value": c["id"]} for c in categories],
            [{"label": "Unlabelled", "value": queries.NO_LABEL}]
            + [{"label": name, "value": name} for name in names],
            label + (" (filtered)" if filtered else ""),
            page == 0,
            page >= pages - 1,
        )

    if demo:
        return  # the public demo is read-only: no write callbacks at all

    @app.callback(
        Output("fin-version", "data"),
        Input({"type": "fin-cat", "id": ALL}, "value"),
        State("fin-apply-all", "value"),
        State("fin-version", "data"),
        prevent_initial_call=True,
    )
    def change_category(_values, apply_all, version):
        trigger = ctx.triggered_id
        if not isinstance(trigger, dict) or not ctx.triggered:
            return no_update
        category_id = ctx.triggered[0]["value"]
        if category_id is None:
            return no_update
        txn_id, category_id = int(trigger["id"]), int(category_id)
        with open_db(demo) as conn:
            if conn is None or category_id not in db.category_ids(conn).values():
                return no_update
            if apply_all:
                changed = db.apply_to_merchant(conn, txn_id, category_id) > 0
            else:
                changed = db.set_override(conn, txn_id, category_id)
        # Re-rendering the ledger re-fires this callback with unchanged values; the
        # no-op check above keeps that from looping.
        return (version or 0) + 1 if changed else no_update

    @app.callback(
        Output("fin-version", "data", allow_duplicate=True),
        Input({"type": "fin-label", "id": ALL}, "value"),
        State("fin-apply-all", "value"),
        State("fin-version", "data"),
        prevent_initial_call=True,
    )
    def change_label(_values, apply_all, version):
        trigger = ctx.triggered_id
        if not isinstance(trigger, dict) or not ctx.triggered:
            return no_update
        txn_id = int(trigger["id"])
        name = ctx.triggered[0]["value"] or ""
        with open_db(demo) as conn:
            if conn is None:
                return no_update
            if apply_all:
                changed = db.set_label_for_payee(conn, txn_id, name) > 0
            else:
                changed = db.set_label(conn, txn_id, name)
        # Re-rendering the ledger re-fires this callback with unchanged values; the
        # no-op check keeps that from looping.
        return (version or 0) + 1 if changed else no_update

    @app.callback(
        Output("fin-version", "data", allow_duplicate=True),
        Output("fin-meta", "data", allow_duplicate=True),
        Output("fin-newcat-msg", "children"),
        Output("fin-newcat-name", "value"),
        Input("fin-newcat-btn", "n_clicks"),
        State("fin-newcat-name", "value"),
        State("fin-newcat-kind", "value"),
        State("fin-version", "data"),
        State("fin-meta", "data"),
        prevent_initial_call=True,
    )
    def add_category(_clicks, name, kind, version, meta):
        with open_db(demo) as conn:
            if conn is None:
                return no_update, no_update, "No finance data yet.", no_update
            error = db.add_category(conn, name or "", kind or "")
        if error:
            return no_update, no_update, error, no_update
        added = f"Added '{' '.join(name.split())}'."
        return (version or 0) + 1, (meta or 0) + 1, added, ""

    @app.callback(
        Output("fin-version", "data", allow_duplicate=True),
        Output("fin-meta", "data", allow_duplicate=True),
        Output("fin-add-msg", "children"),
        Output("fin-add-amount", "value"),
        Output("fin-add-desc", "value"),
        Input("fin-add-btn", "n_clicks"),
        State("fin-add-date", "date"),
        State("fin-add-amount", "value"),
        State("fin-add-desc", "value"),
        State("fin-add-cat", "value"),
        State("fin-version", "data"),
        State("fin-meta", "data"),
        prevent_initial_call=True,
    )
    def add_entry(_clicks, date_text, amount, description, category_id, version, meta):
        keep = (no_update, no_update)
        today = datetime.now(IST).date()
        with open_db(demo) as conn:
            if conn is None:
                return *keep, "No finance data yet.", *keep
            error = db.add_manual(
                conn,
                date_text=date_text or "",
                amount_text=amount or "",
                description=description or "",
                category_id=category_id,
                today=today,
            )
        if error:
            return *keep, error, *keep
        month = views.month_label((date_text or "").strip()[:7] or today.isoformat()[:7])
        return (version or 0) + 1, (meta or 0) + 1, f"Added to {month}.", "", ""

    @app.callback(
        Output("fin-version", "data", allow_duplicate=True),
        Output("fin-meta", "data", allow_duplicate=True),
        Input({"type": "fin-del", "id": ALL}, "n_clicks"),
        State("fin-version", "data"),
        State("fin-meta", "data"),
        prevent_initial_call=True,
    )
    def delete_entry(_clicks, version, meta):
        trigger = ctx.triggered_id
        # Freshly rendered buttons fire with n_clicks=0; only a real click deletes.
        if not isinstance(trigger, dict) or not ctx.triggered or not ctx.triggered[0]["value"]:
            return no_update, no_update
        with open_db(demo) as conn:
            if conn is None or not db.delete_manual(conn, int(trigger["id"])):
                return no_update, no_update
        return (version or 0) + 1, (meta or 0) + 1

    @app.callback(
        Output("fin-review-state", "children"),
        Output("fin-review-btn", "children"),
        Input("fin-review-btn", "n_clicks"),
        Input("fin-month", "value"),
    )
    def review(_clicks, month):
        if not month:
            return "", "Mark month reviewed"
        with open_db(demo) as conn:
            if conn is None:
                return "", "Mark month reviewed"
            reviewed = queries.is_month_reviewed(conn, month)
            if ctx.triggered_id == "fin-review-btn":
                db.mark_month_reviewed(conn, month, reviewed=not reviewed)
                reviewed = queries.is_month_reviewed(conn, month)
        if reviewed:
            return f"Reviewed {reviewed[:10]}", "Mark as not reviewed"
        return "Not reviewed yet", "Mark month reviewed"

    @app.callback(
        Output("fin-sync-state", "children"),
        Output("fin-sync-btn", "disabled"),
        Output("fin-sync-poll", "disabled"),
        Output("fin-sync-at", "data"),
        Output("fin-version", "data", allow_duplicate=True),
        Output("fin-meta", "data", allow_duplicate=True),
        Input("fin-sync-btn", "n_clicks"),
        Input("fin-sync-poll", "n_intervals"),
        State("fin-sync-at", "data"),
        State("fin-version", "data"),
        State("fin-meta", "data"),
        prevent_initial_call=True,
    )
    def sync_now(_clicks, _ticks, requested_at, version, meta):
        """Drop the request marker, then poll until a run that started after it ends.
        The host's systemd path unit does the actual sync (see sync_request)."""
        if ctx.triggered_id == "fin-sync-btn":
            sync_request.request(current_app.config["FINANCE_DATA_DIR"])
            return "Sync requested…", True, False, sync_request.now_stamp(), no_update, no_update
        if not requested_at:
            return "", False, True, None, no_update, no_update
        with open_db() as conn:
            run = queries.last_run(conn) if conn is not None else None
        state = sync_request.outcome(run, requested_at)
        if state == "done":
            # Bumping both re-renders the status panel (new last run) and the data.
            return "", False, True, None, (version or 0) + 1, (meta or 0) + 1
        if state == "stuck":
            msg = "No sync started. Is finance-sync.path enabled on the server?"
            return msg, False, True, None, no_update, no_update
        label = "Syncing with Gmail…" if state == "running" else "Sync requested…"
        return label, True, False, requested_at, no_update, no_update
