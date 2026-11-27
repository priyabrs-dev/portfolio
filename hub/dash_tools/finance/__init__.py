"""Personal finance review: private Dash tool over the local finance SQLite DB.

Data arrives via the separate sync job (`hub.finance_sync`); this app only reads, plus
category overrides, manual entries and month reviews. It never runs migrations or imports
Google libs.
"""

from __future__ import annotations

import dash
from flask import Flask

from ...registry import Tool
from ...services.finance.queries import parse_accounts
from .._shell import make_dash_app
from .callbacks import register_callbacks
from .layout import build_layout


def init_dash(server: Flask, tool: Tool) -> dash.Dash:
    parse_accounts(server.config["FINANCE_ACCOUNTS"])  # fail at startup, not per request
    app = make_dash_app(server, tool, __name__)
    app.layout = build_layout(tool)
    register_callbacks(app)
    return app
