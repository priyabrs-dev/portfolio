"""Public, read-only copy of the finance dashboard over synthetic data.

Reuses the private tool's layout and callbacks with demo=True: a "for display only"
disclaimer, editing controls hidden and their callbacks never registered, and data from
`services.finance.demo_data` instead of the real DB.
"""

from __future__ import annotations

import dash
from flask import Flask

from ...registry import Tool
from .._shell import make_dash_app
from ..finance.callbacks import register_callbacks
from ..finance.layout import build_layout


def init_dash(server: Flask, tool: Tool) -> dash.Dash:
    app = make_dash_app(server, tool, __name__)
    app.layout = build_layout(tool, demo=True)
    register_callbacks(app, demo=True)
    return app
