"""Mount every `kind = "dash"` tool from the registry onto the Flask server.

Each tool is a package exposing `init_dash(server, tool) -> dash.Dash`.
Register callbacks with `app.callback` (never the global `dash.callback`):
global callbacks attach to *every* Dash app on the server.
"""

from __future__ import annotations

import importlib

from flask import Flask

from ..registry import Registry
from . import theme  # noqa: F401  (registers the shared Plotly template)


def mount_all(server: Flask, registry: Registry) -> None:
    for tool in registry.of_kind("dash"):
        module = importlib.import_module(tool.dash_module)
        module.init_dash(server, tool)
