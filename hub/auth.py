"""Single-owner authentication. Public tools never touch this; it only gates
`private` tools and lets the owner preview unlisted/private entries in the gallery."""

from __future__ import annotations

from flask import (
    Blueprint,
    current_app,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_wtf import FlaskForm
from werkzeug.security import check_password_hash
from wtforms import PasswordField
from wtforms.validators import DataRequired

from .extensions import limiter

bp = Blueprint("auth", __name__)


class LoginForm(FlaskForm):
    password = PasswordField("Password", validators=[DataRequired()])


class LogoutForm(FlaskForm):
    pass


def is_owner() -> bool:
    return session.get("owner") is True


def safe_next(target: str | None) -> str:
    """Only allow same-site relative redirects (blocks //evil.com and backslash tricks)."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("main.index")


@bp.route("/login", methods=["GET", "POST"])
@limiter.limit(lambda: current_app.config["LOGIN_RATE"], methods=["POST"])
def login():
    form = LoginForm()
    error = None
    pw_hash = current_app.config["ADMIN_PASSWORD_HASH"]
    if form.validate_on_submit():
        if pw_hash and check_password_hash(pw_hash, form.password.data):
            session.clear()
            session.permanent = True
            session["owner"] = True
            return redirect(safe_next(request.args.get("next")))
        error = (
            "Incorrect password."
            if pw_hash
            else "Login is disabled: ADMIN_PASSWORD_HASH is unset."
        )
    return render_template("auth/login.html", form=form, error=error)


@bp.post("/logout")
def logout():
    if LogoutForm().validate_on_submit():
        session.clear()
    return redirect(url_for("main.index"))


@bp.get("/auth/verify")
@limiter.exempt
def verify():
    """Caddy `forward_auth` target for private tools running in their own containers."""
    return ("", 200) if is_owner() else ("", 401)
