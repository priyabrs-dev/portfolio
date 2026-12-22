from __future__ import annotations

from flask import Blueprint, Response, current_app, render_template

from ..auth import is_owner
from ..extensions import limiter

bp = Blueprint("main", __name__)


@bp.get("/")
def index():
    registry = current_app.extensions["tool_registry"]
    return render_template("index.html", featured=registry.featured(owner=is_owner()))


@bp.get("/healthz")
@limiter.exempt
def healthz():
    return {"status": "ok"}


@bp.get("/privacy")
def privacy():
    return render_template("privacy.html")


@bp.get("/robots.txt")
def robots():
    # Private/unlisted tools are kept out of indexes via X-Robots-Tag rather than
    # listed here, which would advertise their URLs.
    return Response("User-agent: *\nDisallow: /login\n", mimetype="text/plain")
