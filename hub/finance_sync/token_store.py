"""Encrypted-at-rest storage for the Gmail OAuth token (authorized-user JSON).

The token grants read access to the whole mailbox, so it is Fernet-encrypted with
FINANCE_TOKEN_KEY, which only the sync job receives. Refreshing access tokens happens in
memory; the refresh token never changes, so the file can be mounted read-only.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from cryptography.fernet import Fernet, InvalidToken

SCOPE = "https://www.googleapis.com/auth/gmail.readonly"


class TokenError(RuntimeError):
    pass


def generate_key() -> str:
    return Fernet.generate_key().decode()


def _fernet(key: str) -> Fernet:
    if not key:
        raise TokenError("FINANCE_TOKEN_KEY is not set (generate one with `make finance-key`)")
    try:
        return Fernet(key.encode())
    except ValueError as exc:
        raise TokenError("FINANCE_TOKEN_KEY is not a valid Fernet key") from exc


def save(path: str | Path, info: dict, key: str) -> None:
    data = _fernet(key).encrypt(json.dumps(info).encode())
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "wb") as fh:
        fh.write(data)


def load(path: str | Path, key: str) -> dict:
    try:
        blob = Path(path).read_bytes()
    except FileNotFoundError as exc:
        raise TokenError(f"token file not found: {path} (run `make auth-gmail`)") from exc
    try:
        info = json.loads(_fernet(key).decrypt(blob))
    except InvalidToken as exc:
        raise TokenError("token file could not be decrypted with FINANCE_TOKEN_KEY") from exc
    if not info.get("refresh_token"):
        raise TokenError("token has no refresh_token; re-run `make auth-gmail`")
    return info


def credentials(path: str | Path, key: str):
    """google.oauth2 Credentials limited to the read-only Gmail scope."""
    from google.oauth2.credentials import Credentials

    return Credentials.from_authorized_user_info(load(path, key), scopes=[SCOPE])
