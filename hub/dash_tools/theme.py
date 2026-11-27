"""Plotly template matching the site palette. Imported once by `dash_tools`."""

import plotly.graph_objects as go
import plotly.io as pio

BG = "#0b0f17"
SURFACE = "#161f30"
BORDER = "#26354a"
FG = "#f8fafc"
MUTED = "#94a3b8"
COLORWAY = [
    "#6366f1", "#10b981", "#8b5cf6", "#38bdf8", "#f59e0b", "#f472b6", "#2dd4bf", "#fb923c",
]

_axis = dict(gridcolor=BORDER, linecolor=BORDER, zerolinecolor=BORDER, tickcolor=BORDER)

pio.templates["hub"] = go.layout.Template(
    layout=dict(
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family="Inter, ui-sans-serif, system-ui, sans-serif", color=MUTED, size=13),
        title=dict(font=dict(family="Space Grotesk, Inter, sans-serif", color=FG)),
        colorway=COLORWAY,
        xaxis=_axis,
        yaxis=_axis,
        legend=dict(bgcolor="rgba(0,0,0,0)", orientation="h", y=1.08, x=0),
        hoverlabel=dict(bgcolor=SURFACE, bordercolor=BORDER, font=dict(color=FG)),
        margin=dict(l=56, r=16, t=40, b=44),
    )
)
pio.templates.default = "plotly_dark+hub"
