"""Request-level enforcement of tool visibility.

Every Dash route (page, `_dash-layout`, `_dash-update-component`, component suites,
assets) lives under the tool's `/tools/<slug>/` prefix, so one prefix check guards
all of it.
"""

from __future__ import annotations

from flask import Flask, abort, redirect, request, url_for

from .auth import is_owner
from .registry import Registry

SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})
STATIC_DASH_MARKERS = ("/_dash-component-suites/", "/assets/")


def same_origin() -> bool:
    """Reject cross-site writes. SameSite=Lax cookies already block most CSRF, but once
    SESSION_COOKIE_DOMAIN covers subdomains, a sibling subdomain counts as same-site."""
    fetch_site = request.headers.get("Sec-Fetch-Site")
    if fetch_site and fetch_site not in ("same-origin", "none"):
        return False
    origin = request.headers.get("Origin")
    return not origin or origin == request.host_url.rstrip("/")


def init_visibility(app: Flask, registry: Registry) -> None:
    private = registry.prefixes("private")
    hidden = registry.prefixes("private", "unlisted")

    @app.before_request
    def _guard_private_tools():
        if not private or not request.path.startswith(private):
            return None
        if not is_owner():
            is_xhr = "/_dash-" in request.path or request.headers.get("HX-Request")
            if request.method != "GET" or is_xhr:
                abort(401)
            return redirect(url_for("auth.login", next=request.path))
        if request.method not in SAFE_METHODS and not same_origin():
            abort(403)
        return None

    @app.after_request
    def _noindex_hidden_tools(response):
        if hidden and request.path.startswith(hidden):
            response.headers["X-Robots-Tag"] = "noindex, nofollow"
        if (
            private
            and request.path.startswith(private)
            and not any(m in request.path for m in STATIC_DASH_MARKERS)
        ):
            # Pages and callback responses carry private data: keep them out of caches.
            response.headers["Cache-Control"] = "no-store"
        return response
