"""Compound Growth Explorer: sample public Dash tool."""

from __future__ import annotations

import dash
from flask import Flask

from ...registry import Tool
from .._shell import make_dash_app
from .callbacks import register_callbacks
from .layout import build_layout


def init_dash(server: Flask, tool: Tool) -> dash.Dash:
    app = make_dash_app(server, tool, __name__)
    app.layout = build_layout(tool)
    register_callbacks(app)
    return app
