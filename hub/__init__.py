"""Application factory."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from flask import Flask, render_template, url_for
from werkzeug.middleware.proxy_fix import ProxyFix

from .config import DEV_SECRET, get_config
from .content import SITE
from .extensions import limiter
from .registry import load_registry


def create_app(config_name: str | None = None, **overrides) -> Flask:
    app = Flask(__name__)
    app.config.from_object(get_config(config_name))
    app.config.update(overrides)
    app.config.setdefault(
        "FINANCE_DB_PATH", str(Path(app.config["FINANCE_DATA_DIR"]) / "finance.db")
    )

    # "change-me" is the value in the public .env.example: sessions signed with it can be forged.
    unsafe = {DEV_SECRET, "change-me", ""}
    if not (app.debug or app.testing) and app.config["SECRET_KEY"] in unsafe:
        raise RuntimeError("SECRET_KEY must be set in production (see .env.example).")

    limiter.init_app(app)

    registry = load_registry(app.config["TOOLS_FILE"])
    app.extensions["tool_registry"] = registry

    from . import auth
    from .blueprints import main, tools
    from .visibility import init_visibility

    app.register_blueprint(main.bp)
    app.register_blueprint(tools.bp)
    app.register_blueprint(auth.bp)
    init_visibility(app, registry)
    _register_template_helpers(app)
    _register_error_pages(app)

    from .dash_tools import mount_all

    mount_all(app, registry)

    if app.config["USE_WHITENOISE"]:
        from whitenoise import WhiteNoise

        app.wsgi_app = WhiteNoise(
            app.wsgi_app,
            root=str(Path(app.static_folder)),
            prefix="static/",
            max_age=31536000,  # URLs are versioned with ?v=<git sha>
        )
    if app.config["TRUST_PROXY"]:
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1)

    return app


def _register_template_helpers(app: Flask) -> None:
    from .auth import LogoutForm, is_owner

    def asset_url(filename: str) -> str:
        return url_for("static", filename=filename, v=app.config["ASSET_VERSION"])

    @app.context_processor
    def inject_globals():
        owner = is_owner()
        return {
            "site": SITE,
            "asset_url": asset_url,
            "is_owner": owner,
            "logout_form": LogoutForm() if owner else None,
            "current_year": date.today().year,
        }

    app.jinja_env.globals["asset_url"] = asset_url


def _register_error_pages(app: Flask) -> None:
    messages = {
        401: ("Sign-in required", "This tool is private."),
        403: ("Forbidden", "That request was blocked."),
        404: ("Page not found", "That page doesn't exist, or it has moved."),
        413: ("Request too large", "That upload exceeds the size limit."),
        429: ("Slow down", "Too many requests. Try again in a minute."),
        500: ("Something broke", "An unexpected error occurred. It has been logged."),
    }

    def handler(error):
        code = getattr(error, "code", 500) or 500
        title, message = messages.get(code, messages[500])
        return render_template("errors/error.html", code=code, title=title, message=message), code

    for code in messages:
        app.register_error_handler(code, handler)
