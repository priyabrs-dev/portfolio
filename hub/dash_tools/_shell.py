"""Shared Dash HTML shell: gives every Dash tool the site's navbar, fonts and
Tailwind stylesheet so tools look like the rest of the site."""

from __future__ import annotations

import dash
from flask import Flask, render_template

from ..registry import Tool

_PLACEHOLDERS = ("metas", "title", "favicon", "css", "app_entry", "config", "scripts", "renderer")


def build_index_string(server: Flask, tool: Tool) -> str:
    # Rendered once at mount time. Dash's {%...%} placeholders are passed in as
    # values so Jinja never tries to parse them.
    placeholders = {name: "{%" + name + "%}" for name in _PLACEHOLDERS}
    with server.test_request_context("/"):
        return render_template("dash_shell.html", dash=placeholders, tool=tool, is_owner=False)


def make_dash_app(server: Flask, tool: Tool, module_name: str) -> dash.Dash:
    """Create a Dash app mounted at the tool's prefix with the shared shell."""
    prefix = tool.path_prefix
    return dash.Dash(
        module_name,
        server=server,
        routes_pathname_prefix=prefix,
        requests_pathname_prefix=prefix,
        title=f"{tool.title}",
        index_string=build_index_string(server, tool),
        suppress_callback_exceptions=True,
        serve_locally=True,
        update_title=None,
    )
