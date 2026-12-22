"""Pure render helpers: DB rows / summaries -> Dash components and Plotly figures."""

from __future__ import annotations

from datetime import UTC, datetime

import plotly.graph_objects as go
from dash import dcc, html

from ...services.finance.money import format_inr
from ...services.finance.queries import MonthSummary

STALE_AFTER_HOURS = 24
GMAIL_LINK = "https://mail.google.com/mail/u/0/#all/{}"


def month_label(month: str) -> str:
    return datetime.strptime(month, "%Y-%m").strftime("%b %Y")  # noqa: DTZ007


def _age_hours(stamp: str | None, now: datetime) -> float | None:
    if not stamp:
        return None
    moment = datetime.strptime(stamp, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    return (now - moment).total_seconds() / 3600


def _ago(hours: float) -> str:
    if hours < 1:
        return "under an hour ago"
    if hours < 48:
        return f"{hours:.0f} h ago"
    return f"{hours / 24:.0f} days ago"


def empty_state(message: str) -> html.Div:
    return html.Div(
        className="card notice notice-warn",
        children=[html.Span(message)],
    )


def status_panel(last_run, unparsed_rows, now: datetime | None = None) -> list:
    now = now or datetime.now(UTC)
    items: list = []
    if last_run is None:
        return [empty_state("No sync has run yet. Run `make sync-finance` (see docs/finance.md).")]
    hours = _age_hours(last_run["finished_at"] or last_run["started_at"], now)
    line = [
        html.Span(f"Last sync {_ago(hours)}" if hours is not None else "Last sync: unknown"),
        html.Span(f"status: {last_run['status']}", className="badge"),
        html.Span(f"{last_run['parsed']} new · {last_run['skipped']} skipped"),
    ]
    stale = hours is None or hours > STALE_AFTER_HOURS
    warn = last_run["status"] in ("auth_failed", "error") or stale
    items.append(html.Div(line, className="card notice" + (" notice-warn" if warn else "")))
    if last_run["status"] == "auth_failed":
        items.append(
            empty_state(
                "Gmail access expired or was revoked. Re-run `make auth-gmail` on your laptop "
                "and copy the new token to the server."
            )
        )
    elif last_run["status"] == "error":
        items.append(empty_state(f"Last sync failed: {last_run['error'] or 'see job logs'}"))
    elif stale:
        items.append(empty_state("No successful sync in the last 24 hours. Check the timer."))
    if unparsed_rows:
        links = [
            html.A(
                f"{r['received_at'][:10]} ({r['status']})",
                href=GMAIL_LINK.format(r["gmail_id"].split("#")[0]),
                target="_blank",
                rel="noopener noreferrer",
                className="link",
            )
            for r in unparsed_rows[:10]
        ]
        items.append(
            html.Div(
                [html.Span(f"{len(unparsed_rows)} alert(s) this month were not recognised:"),
                 *links],
                className="card notice notice-warn",
            )
        )
    return items


def _stat(label: str, value: str, note: str = "", accent: str = "") -> html.Div:
    children = [
        html.P(label, className="stat-label"),
        html.P(value, className=f"stat-value {accent}".strip()),
    ]
    if note:
        children.append(html.P(note, className="stat-note"))
    return html.Div(children, className="card p-4")


def summary_cards(s: MonthSummary) -> list[html.Div]:
    rate = f"{s.savings_rate:.0%} savings rate" if s.savings_rate is not None else "no income"
    foreign = f"{s.foreign_count} foreign-currency txn not included" if s.foreign_count else ""
    net_accent = "text-live" if s.net_minor >= 0 else "text-amber-300"
    return [
        _stat("Spending", format_inr(s.spend_minor), foreign),
        _stat("Income", format_inr(s.income_minor)),
        _stat("Investments", format_inr(s.invested_minor)),
        _stat("Net savings", format_inr(s.net_minor), rate, net_accent),
    ]


def _empty_fig(message: str = "No data for this month") -> go.Figure:
    fig = go.Figure()
    fig.update_layout(
        template="plotly_dark+hub",
        xaxis={"visible": False},
        yaxis={"visible": False},
        annotations=[{"text": message, "showarrow": False, "font": {"size": 14}}],
    )
    return fig


MAX_GROUPS = 8  # palette size; the long tail is folded into "Other"


def _fold(totals: dict[str, int]) -> list[tuple[str, int]]:
    ranked = sorted(totals.items(), key=lambda kv: -kv[1])
    if len(ranked) <= MAX_GROUPS:
        return ranked
    head, tail = ranked[: MAX_GROUPS - 1], ranked[MAX_GROUPS - 1 :]
    return [*head, ("Other", sum(v for _, v in tail))]


def group_title(by: str) -> str:
    return "label" if by == "label" else "category"


def donut(rows: list[tuple[str, int]]) -> go.Figure:
    if not rows:
        return _empty_fig()
    rows = _fold(dict(rows))
    fig = go.Figure(
        go.Pie(
            labels=[r[0] for r in rows],
            values=[r[1] / 100 for r in rows],
            hole=0.62,
            sort=False,
            textinfo="percent",
            hovertemplate="%{label}<br>₹%{value:,.0f}<extra></extra>",
        )
    )
    fig.update_layout(template="plotly_dark+hub", showlegend=True,
                      legend={"orientation": "v", "x": 1, "y": 0.5},
                      margin={"l": 8, "r": 8, "t": 8, "b": 8})
    return fig


def daily_bars(rows: list[tuple[str, str, int]]) -> go.Figure:
    """Stacked daily spend; `rows` are (date, group, minor units)."""
    if not rows:
        return _empty_fig()
    totals: dict[str, int] = {}
    for _day, grp, value in rows:
        totals[grp] = totals.get(grp, 0) + value
    keep = {name for name, _ in _fold(totals)[: MAX_GROUPS]}
    series: dict[str, dict[str, int]] = {}
    for day, grp, value in rows:
        name = grp if grp in keep else "Other"
        series.setdefault(name, {})
        series[name][day] = series[name].get(day, 0) + value
    order = [name for name, _ in _fold(totals)]
    fig = go.Figure(
        [
            go.Bar(
                name=name,
                x=list(series[name]),
                y=[v / 100 for v in series[name].values()],
                hovertemplate=f"{name}<br>%{{x|%d %b}}: ₹%{{y:,.0f}}<extra></extra>",
            )
            for name in order
            if name in series
        ]
    )
    fig.update_layout(template="plotly_dark+hub", barmode="stack",
                      xaxis={"type": "date", "tickformat": "%d"},
                      yaxis={"tickprefix": "₹", "separatethousands": True},
                      # Below the plot: with many groups a top legend wraps over the bars.
                      # Pinned to the figure, not the plot: a plot-relative position can be
                      # computed from a stale height on first load and land on the bars.
                      legend={"orientation": "h", "x": 0, "y": 0, "yref": "container",
                              "yanchor": "bottom"},
                      margin={"l": 56, "r": 8, "t": 8, "b": 32})
    return fig


def month_bars(summaries: list[MonthSummary]) -> go.Figure:
    if not any(s.count for s in summaries):
        return _empty_fig()
    months = [month_label(s.month) for s in summaries]
    fig = go.Figure(
        [
            go.Bar(name="Spending", x=months, y=[s.spend_minor / 100 for s in summaries]),
            go.Bar(name="Income", x=months, y=[s.income_minor / 100 for s in summaries]),
            go.Bar(name="Invested", x=months, y=[s.invested_minor / 100 for s in summaries]),
        ]
    )
    fig.update_layout(template="plotly_dark+hub", barmode="group",
                      yaxis={"tickprefix": "₹", "separatethousands": True},
                      hovermode="x unified", margin={"l": 56, "r": 8, "t": 32, "b": 32})
    return fig


def account_label(instrument: str, last4: str | None) -> str:
    kind = "Card" if instrument == "card" else "A/c"
    return f"{kind} ··{last4 or '----'}"


def ledger_rows(
    rows, categories, empty: str = "No transactions this month.", *, editable: bool = True
) -> list[html.Tr]:
    """Table body only: the headings and filters are static (see layout.py).

    editable=False (the public demo) renders category and label as plain text."""
    if not rows:
        return [html.Tr(html.Td(empty, colSpan=6, className="!text-muted"))]
    options = [{"label": c["name"], "value": c["id"]} for c in categories]
    body_rows = []
    for r in rows:
        credit = r["outflow"] < 0
        sign = "+" if credit else "−"
        amount = (
            format_inr(r["amount_minor"], decimals=True).replace("₹", f"{sign}₹")
            if r["currency"] == "INR"
            else f"{sign}{r['currency']} {r['amount_minor'] / 100:,.2f}"
        )
        if r["template"] == "manual" and editable:
            account = [
                "Manual ",
                html.Button(
                    "Delete", id={"type": "fin-del", "id": r["id"]}, n_clicks=0, className="link"
                ),
            ]
        else:
            account = account_label(r["instrument"], r["account_last4"])
        dropdown = dcc.Dropdown(
            id={"type": "fin-cat", "id": r["id"]},
            options=options,
            value=r["cat_id"],
            clearable=False,
            className="dash-select min-w-48",
        )
        label_input = dcc.Input(
            id={"type": "fin-label", "id": r["id"]},
            type="text",
            value=r["label"] or "",
            placeholder="add label",
            debounce=True,
            maxLength=30,
            list="fin-label-options",
            className="input min-w-36",
        )
        body_rows.append(
            html.Tr(
                [
                    html.Td(r["txn_date"], className="whitespace-nowrap"),
                    html.Td(r["counterparty"]),
                    html.Td(account, className="whitespace-nowrap text-muted"),
                    html.Td(
                        amount,
                        className="whitespace-nowrap text-live" if credit else "whitespace-nowrap",
                    ),
                    html.Td(dropdown if editable else r["cat"]),
                    html.Td(label_input if editable else (r["label"] or "")),
                ]
            )
        )
    return body_rows
