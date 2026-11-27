"""Minimal Gmail REST client (messages.list / messages.get) with retry and backoff.

Uses google-auth's AuthorizedSession instead of google-api-python-client to keep the
job small. `session` is anything with a requests-style `.get(url, params=, timeout=)`.
"""

from __future__ import annotations

import random
import re
import time
from collections.abc import Callable, Iterator

from ..services.finance.models import RawMessage

API = "https://gmail.googleapis.com/gmail/v1/users/me/messages"
RETRY_STATUS = {429, 500, 502, 503, 504}
# Gmail also reports throttling as 403; only these reasons are worth retrying.
RATE_LIMIT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "RATE_LIMIT_EXCEEDED"}


class GmailError(RuntimeError):
    """Carries only the HTTP status and Google's reason code, never response bodies."""

    def __init__(self, status: int, reason: str = ""):
        super().__init__(f"Gmail API returned HTTP {status}" + (f" ({reason})" if reason else ""))
        self.status = status
        self.reason = reason


def _error_reason(resp) -> str:
    """The machine-readable reason code, or ''. Free-text messages are ignored."""
    try:
        error = resp.json()["error"]
        entries = [*(error.get("errors") or ()), *(error.get("details") or ())]
        codes = [e.get("reason") for e in entries if isinstance(e, dict)]
    except Exception:  # noqa: BLE001 - an odd error body must not mask the HTTP status
        return ""
    valid = [c for c in codes if isinstance(c, str) and re.fullmatch(r"[A-Za-z_]{1,64}", c)]
    return next((c for c in valid if c in RATE_LIMIT_REASONS), valid[0] if valid else "")


class GmailClient:
    def __init__(
        self,
        session,
        *,
        max_retries: int = 5,
        sleep: Callable[[float], None] = time.sleep,
        timeout: float = 30,
    ):
        self.session = session
        self.max_retries = max_retries
        self.sleep = sleep
        self.timeout = timeout

    def _get(self, url: str, params: dict) -> dict:
        for attempt in range(self.max_retries + 1):
            resp = self.session.get(url, params=params, timeout=self.timeout)
            if resp.status_code == 200:
                return resp.json()
            reason = _error_reason(resp)
            throttled = resp.status_code == 429 or reason in RATE_LIMIT_REASONS
            retry = throttled or resp.status_code in RETRY_STATUS
            if not retry or attempt == self.max_retries:
                raise GmailError(resp.status_code, reason)
            # Quotas are per minute, so throttling waits longer: 2+4+8+16+32 > 60 s.
            delay = min(2 ** (attempt + 1), 64) if throttled else min(2**attempt, 32)
            self.sleep(delay + random.random())  # noqa: S311 - jitter only
        raise AssertionError("unreachable")

    def list_ids(self, query: str) -> Iterator[str]:
        params = {"q": query, "maxResults": 100}
        while True:
            data = self._get(API, params)
            for item in data.get("messages") or ():
                yield item["id"]
            token = data.get("nextPageToken")
            if not token:
                return
            params = {**params, "pageToken": token}

    def get(self, msg_id: str) -> RawMessage:
        data = self._get(f"{API}/{msg_id}", {"format": "full"})
        payload = data.get("payload") or {}
        headers = tuple((h["name"], h["value"]) for h in payload.get("headers") or ())
        return RawMessage(
            gmail_id=data["id"],
            internal_date_ms=int(data.get("internalDate", 0)),
            headers=headers,
            payload=payload,
        )
