"""Shared Flask extensions (initialised in create_app)."""

from __future__ import annotations

from flask import current_app, request
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address

DASH_CALLBACK_SUFFIX = "/_dash-update-component"


def client_ip() -> str:
    """Real visitor IP. Cloudflare's header is trusted only when BEHIND_CLOUDFLARE is set,
    because anyone hitting the origin directly could spoof it."""
    if current_app.config.get("BEHIND_CLOUDFLARE"):
        cf_ip = request.headers.get("CF-Connecting-IP")
        if cf_ip:
            return cf_ip
    return get_remote_address()


def _exempt_from_default_limit() -> bool:
    """The default limit covers only Dash callbacks, and never the logged-in owner
    (editing a ledger fires many callbacks; the owner is not an abuse risk)."""
    if not request.path.endswith(DASH_CALLBACK_SUFFIX):
        return True
    from .auth import is_owner  # local import: auth imports this module

    return is_owner()


# Default limit applies only to Dash callback POSTs (the expensive part of public tools).
# Storage is in-process memory: no Redis needed; each Gunicorn worker counts separately.
limiter = Limiter(
    key_func=client_ip,
    default_limits=[lambda: current_app.config["DASH_CALLBACK_RATE"]],
    default_limits_exempt_when=_exempt_from_default_limit,
)
