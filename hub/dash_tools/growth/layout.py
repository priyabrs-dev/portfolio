from __future__ import annotations

from dash import dcc, html

from ...registry import Tool
from ...services.growth import LIMITS


def _field(label: str, field_id: str, value: float, step: float, suffix: str = "") -> html.Div:
    lo, hi = LIMITS[field_id.removeprefix("growth-")]
    label_el = html.Label(f"{label}{suffix}", htmlFor=field_id, className="label")
    input_el = dcc.Input(
        id=field_id,
        type="number",
        value=value,
        min=lo,
        max=hi,
        step=step,
        debounce=True,
        className="input",
    )
    return html.Div([label_el, input_el])


def build_layout(tool: Tool) -> html.Div:
    # Header
    eyebrow = html.P("Tool", className="eyebrow")
    title = html.H1(tool.title, className="section-title")
    lead = html.P(tool.description, className="tool-lead")

    # Sidebar: inputs
    controls = html.Div(
        className="card tool-controls",
        children=[
            _field("Starting amount", "growth-principal", 10_000, 500),
            _field("Monthly contribution", "growth-monthly", 500, 50),
            _field("Annual return", "growth-rate", 7, 0.5, " (%)"),
            _field("Years", "growth-years", 25, 1),
        ],
    )

    # Main column: summary cards (filled by callback) + chart
    summary = html.Div(id="growth-summary", className="stat-grid")
    chart = html.Div(
        className="card chart-panel",
        children=dcc.Graph(
            id="growth-chart",
            config={"displayModeBar": False, "responsive": True},
            style={"height": "26rem"},
        ),
    )
    results = html.Div([summary, chart], className="tool-results")

    body = html.Div([controls, results], className="tool-layout")
    return html.Div([eyebrow, title, lead, body], className="tool-page")
