from __future__ import annotations

from dash import dcc, html

from ...registry import Tool
from ...services.finance import db

GRAPH_CONFIG = {"displayModeBar": False, "responsive": True}


def _chart(title: str, graph_id: str, height: str = "20rem", title_id: str | None = None):
    heading = html.H2(title, id=title_id, className="chart-title") if title_id else html.H2(
        title, className="chart-title"
    )
    graph = dcc.Graph(id=graph_id, config=GRAPH_CONFIG, style={"height": height})
    return html.Div([heading, graph], className="card chart-panel")


def build_layout(tool: Tool, *, demo: bool = False) -> html.Div:
    """demo=True: the public read-only copy. Editing controls stay in the tree (callback
    outputs must exist) but are hidden, and their callbacks are never registered."""
    hidden = {"display": "none"} if demo else None

    # Header
    eyebrow = html.P("Demo" if demo else "Private tool", className="eyebrow")
    title = html.H1(tool.title, className="section-title")
    lead = html.P(tool.description, className="tool-lead")

    # Sync health: last run, stale/auth warnings, unparsed alerts (filled by callback)
    status = html.Div(id="fin-status", className="mt-6 space-y-3")
    # Sync now: asks the host to run the sync job (the web app never touches Gmail)
    sync_button = html.Button(
        "Sync now", id="fin-sync-btn", n_clicks=0, className="btn-ghost", style=hidden
    )
    sync_state = html.Span(id="fin-sync-state", className="toolbar-field text-muted")
    sync_poll = dcc.Interval(id="fin-sync-poll", interval=5000, disabled=True)
    sync_bar = html.Div([sync_button, sync_state, sync_poll], className="toolbar !mt-3")

    # Toolbar: month picker + review toggle
    month_picker = html.Div(
        className="w-56",
        children=[
            html.Label("Month", htmlFor="fin-month", className="label"),
            dcc.Dropdown(id="fin-month", clearable=False, className="dash-select"),
        ],
    )
    review_button = html.Button(
        "Mark month reviewed", id="fin-review-btn", n_clicks=0, className="btn-ghost",
        style=hidden,
    )
    review_state = html.Span(
        id="fin-review-state", className="toolbar-field text-muted", style=hidden
    )
    group_by = html.Div(
        children=[
            html.Label("Group charts by", htmlFor="fin-group", className="label"),
            dcc.RadioItems(
                id="fin-group",
                options=[{"label": "Category", "value": "category"},
                         {"label": "Label", "value": "label"}],
                value="category",
                inline=True,
                className="radio-row",
            ),
        ]
    )
    toolbar = html.Div(
        [month_picker, group_by, review_button, review_state], className="toolbar"
    )

    # KPI cards
    summary = html.Div(id="fin-summary", className="stat-grid-4 mt-6")

    # Charts
    breakdown = _chart(
        "Spending and investments by category", "fin-donut", title_id="fin-donut-title"
    )
    velocity = _chart("Daily outflow by category", "fin-daily", title_id="fin-daily-title")
    charts = html.Div([breakdown, velocity], className="chart-grid mt-6")
    trend = html.Div(_chart("Last 4 months", "fin-mom", "18rem"), className="mt-6")

    # Add a custom category (appears in every row's dropdown)
    new_cat_name = dcc.Input(
        id="fin-newcat-name", type="text", maxLength=32, debounce=False,
        placeholder="New category name", className="input",
    )
    new_cat_kind = dcc.Dropdown(
        id="fin-newcat-kind", clearable=False, className="dash-select", value="expense",
        options=[{"label": k.capitalize(), "value": k} for k in db.CATEGORY_KINDS],
    )
    new_cat_btn = html.Button(
        "Add category", id="fin-newcat-btn", n_clicks=0, className="btn-ghost"
    )
    new_cat_msg = html.Span(id="fin-newcat-msg", className="toolbar-field text-muted")
    add_category = html.Div(
        [html.Div(new_cat_name, className="w-56"), html.Div(new_cat_kind, className="w-40"),
         new_cat_btn, new_cat_msg],
        className="toolbar !mt-0 px-4 pt-4",
        style=hidden,
    )

    # Manual entries: salary, card payments and anything else that sends no alert
    def field(label: str, control, width: str):
        return html.Div(
            [html.Label(label, htmlFor=control.id, className="label"), control], className=width
        )

    # Empty means today. The server rejects future and pre-2000 dates; setting
    # min_date_allowed here would make the calendar open on that month.
    entry_date = dcc.DatePickerSingle(
        id="fin-add-date", placeholder="Today", display_format="DD MMM YYYY",
        first_day_of_week=1, clearable=True,
        className="dash-date",
    )
    entry_amount = dcc.Input(
        id="fin-add-amount", type="text", inputMode="decimal", maxLength=16,
        placeholder="0.00", className="input",
    )
    entry_text = dcc.Input(
        id="fin-add-desc", type="text", maxLength=64, placeholder="Salary, card bill, …",
        className="input",
    )
    entry_category = dcc.Dropdown(id="fin-add-cat", className="dash-select")
    entry_btn = html.Button("Add entry", id="fin-add-btn", n_clicks=0, className="btn-ghost")
    entry_msg = html.Span(id="fin-add-msg", className="toolbar-field text-muted")
    entry_row = html.Div(
        [
            field("Date", entry_date, "w-48"),
            field("Amount (₹)", entry_amount, "w-36"),
            field("Description", entry_text, "w-64"),
            field("Category", entry_category, "w-56"),
            entry_btn,
            entry_msg,
        ],
        className="toolbar !mt-4",
    )
    manual = html.Div(
        [html.H2("Add expense or income", className="chart-title"), entry_row],
        className="card mt-6 p-4",
        style=hidden,
    )

    # Ledger: paginated, category editable per row
    apply_all = dcc.Checklist(
        id="fin-apply-all",
        options=[{"label": " Apply category and label changes to every transaction "
                           "from that payee", "value": "all"}],
        value=[],
        className="px-4 pt-4 text-sm text-muted",
        style=hidden,
    )

    # Headings and filters are static so typing is never lost when rows re-render
    def text_filter(name: str, placeholder: str, **extra):
        return dcc.Input(
            id=f"fin-f-{name}", type="text", debounce=0.4, placeholder=placeholder,
            className="input filter-input", **extra,
        )

    def pick_filter(name: str):
        return dcc.Dropdown(id=f"fin-f-{name}", placeholder="All", className="dash-select")

    filters = [
        text_filter("day", "Day or 1-10", maxLength=5),
        text_filter("payee", "Search payee", maxLength=64),
        pick_filter("account"),
        html.Div(
            [
                text_filter("min", "Min", inputMode="decimal"),
                text_filter("max", "Max", inputMode="decimal"),
            ],
            className="filter-range",
        ),
        pick_filter("category"),
        pick_filter("label"),
    ]
    headings = ("Date", "Payee", "Account", "Amount", "Category", "Label")
    thead = html.Thead(
        [
            html.Tr([html.Th(h) for h in headings]),
            html.Tr([html.Th(f) for f in filters], className="filter-row"),
        ]
    )
    # min height: the filter menus open inside this scroll box and must not be clipped
    table = html.Div(
        [
            html.Datalist(id="fin-label-options"),
            html.Table([thead, html.Tbody(id="fin-ledger")], className="data-table"),
        ],
        className="table-scroll min-h-[24rem]",
    )
    clear_btn = html.Button("Clear filters", id="fin-f-clear", n_clicks=0, className="btn-ghost")
    prev_btn = html.Button("← Newer", id="fin-prev", n_clicks=0, className="btn-ghost")
    next_btn = html.Button("Older →", id="fin-next", n_clicks=0, className="btn-ghost")
    page_label = html.Span(id="fin-page-label")
    pager = html.Div([prev_btn, page_label, next_btn, clear_btn], className="pager")
    ledger = html.Div(
        [
            html.H2("Transactions", className="chart-title px-4 pt-4"),
            add_category,
            apply_all,
            table,
            pager,
        ],
        className="card mt-6",
    )

    # Client-side state: current page, and a version bumped by every write
    stores = [
        dcc.Location(id="fin-url"),
        dcc.Store(id="fin-page", data=0),
        dcc.Store(id="fin-version", data=0),
        dcc.Store(id="fin-meta", data=0),  # bumped when months or categories may change
        dcc.Store(id="fin-sync-at"),  # UTC time of a pending "Sync now" request
    ]

    disclaimer = html.Div(
        [
            html.Strong("For display only.", className="text-amber-100"),
            html.Span(
                "Every transaction, payee and amount here is made up and generated for this "
                "demo. It is not anyone's real financial data, and editing is turned off."
            ),
        ],
        role="note",
        className="card notice notice-warn mt-6",
    ) if demo else None

    return html.Div(
        [
            *stores, eyebrow, title, lead, disclaimer, status, sync_bar, toolbar, summary,
            charts, trend,
            manual, ledger,
        ],
        className="tool-page",
    )
