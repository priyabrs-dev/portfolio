from __future__ import annotations

from flask import Blueprint, current_app, render_template, request

from ..auth import is_owner

bp = Blueprint("tools", __name__)


@bp.get("/tools")
def gallery():
    registry = current_app.extensions["tool_registry"]
    owner = is_owner()
    tag = request.args.get("tag") or None
    context = {
        "tools": registry.gallery(owner=owner, tag=tag),
        "all_tags": registry.tags(owner=owner),
        "active_tag": tag,
    }
    # HTMX tag filtering swaps only the browser block; history restores need the full page.
    partial = request.headers.get("HX-Request") and not request.headers.get(
        "HX-History-Restore-Request"
    )
    template = "tools/_browser.html" if partial else "tools.html"
    response = current_app.make_response(render_template(template, **context))
    response.vary.add("HX-Request")
    return response
