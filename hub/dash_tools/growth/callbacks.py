from __future__ import annotations

import dash
import plotly.graph_objects as go
from dash import Input, Output, html

from ...services.growth import project


def _stat(label: str, value: float, accent: str = "text-fg") -> html.Div:
    return html.Div(
        className="card p-4",
        children=[
            html.P(label, className="text-xs font-medium uppercase tracking-wider text-muted"),
            html.P(f"{value:,.0f}", className=f"mt-1 font-display text-2xl font-bold {accent}"),
        ],
    )


def register_callbacks(app: dash.Dash) -> None:
    @app.callback(
        Output("growth-chart", "figure"),
        Output("growth-summary", "children"),
        Input("growth-principal", "value"),
        Input("growth-monthly", "value"),
        Input("growth-rate", "value"),
        Input("growth-years", "value"),
    )
    def update(principal, monthly, rate, years):
        p = project(principal, monthly, rate, years)
        fig = go.Figure(
            [
                go.Scatter(x=p.years, y=p.balance, name="Balance", mode="lines",
                           line=dict(width=3), fill="tozeroy",
                           fillcolor="rgba(99,102,241,0.12)"),
                go.Scatter(x=p.years, y=p.contributed, name="Contributed", mode="lines",
                           line=dict(width=2, dash="dot")),
            ]
        )
        fig.update_layout(hovermode="x unified", xaxis_title="Year", yaxis_tickformat=",.0f")
        summary = [
            _stat("Final balance", p.final_balance, "text-fg"),
            _stat("Contributed", p.total_contributed, "text-muted"),
            _stat("Growth", p.growth, "text-live"),
        ]
        return fig, summary
