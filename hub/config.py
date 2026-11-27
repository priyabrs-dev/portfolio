"""Environment-driven configuration. Every secret comes from env vars / `.env`."""

from __future__ import annotations

import os
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEV_SECRET = "dev-insecure-change-me"  # noqa: S105 - placeholder, rejected in production


def _bool(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


class BaseConfig:
    SECRET_KEY = os.environ.get("SECRET_KEY", DEV_SECRET)
    ADMIN_PASSWORD_HASH = os.environ.get("ADMIN_PASSWORD_HASH", "")
    TOOLS_FILE = os.environ.get("TOOLS_FILE", str(ROOT / "tools.toml"))
    ASSET_VERSION = os.environ.get("GIT_SHA", "dev")[:12]

    # Proxy / network
    TRUST_PROXY = False  # wrap in ProxyFix (enable only when behind Caddy)
    BEHIND_CLOUDFLARE = _bool("BEHIND_CLOUDFLARE")  # trust CF-Connecting-IP for rate limits
    USE_WHITENOISE = False

    # Sessions
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_DOMAIN = os.environ.get("SESSION_COOKIE_DOMAIN") or None
    PERMANENT_SESSION_LIFETIME = timedelta(days=7)

    # Abuse protection for public tools
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024
    RATELIMIT_STORAGE_URI = "memory://"
    RATELIMIT_HEADERS_ENABLED = True
    DASH_CALLBACK_RATE = os.environ.get("DASH_CALLBACK_RATE", "60/minute")
    LOGIN_RATE = os.environ.get("LOGIN_RATE", "5/minute")

    # Finance tool: SQLite lives outside the package (the image is read-only and must
    # never contain it). Compose mounts /data/finance; locally it is instance/finance.
    # FINANCE_DB_PATH is derived from it in create_app() (after test overrides).
    FINANCE_DATA_DIR = os.environ.get("FINANCE_DATA_DIR") or str(ROOT / "instance" / "finance")
    # Last 4 digits of the accounts to track, comma-separated. Empty tracks everything.
    FINANCE_ACCOUNTS = os.environ.get("FINANCE_ACCOUNTS", "")


class DevelopmentConfig(BaseConfig):
    DEBUG = True


class TestingConfig(BaseConfig):
    TESTING = True
    SECRET_KEY = "test-secret"  # noqa: S105
    WTF_CSRF_ENABLED = False
    RATELIMIT_ENABLED = False


class ProductionConfig(BaseConfig):
    TRUST_PROXY = True
    USE_WHITENOISE = True
    SESSION_COOKIE_SECURE = True
    PREFERRED_URL_SCHEME = "https"


CONFIGS = {
    "development": DevelopmentConfig,
    "testing": TestingConfig,
    "production": ProductionConfig,
}


def get_config(name: str | None = None) -> type[BaseConfig]:
    name = name or os.environ.get("FLASK_CONFIG", "development")
    try:
        return CONFIGS[name]
    except KeyError:
        raise ValueError(
            f"Unknown FLASK_CONFIG {name!r}; expected one of {list(CONFIGS)}"
        ) from None
