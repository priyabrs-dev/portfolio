"""Read a raw .eml file (Gmail: ⋮ > Download message) as a RawMessage. Stdlib only.

Used to preview the dashboard from saved emails and to test the parsers against real
samples, without touching Gmail.
"""

from __future__ import annotations

import base64
import email
import email.policy
import hashlib
from email.message import EmailMessage
from email.utils import parsedate_to_datetime
from pathlib import Path

from .models import RawMessage


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _payload(part: EmailMessage) -> dict:
    if part.is_multipart():
        return {
            "mimeType": part.get_content_type(),
            "parts": [_payload(child) for child in part.iter_parts()],
        }
    return {
        "mimeType": part.get_content_type(),
        "filename": part.get_filename() or "",
        "body": {"data": _b64(part.get_payload(decode=True) or b"")},
    }


def load_eml(path: str | Path) -> RawMessage:
    raw = Path(path).read_bytes()
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    try:
        millis = int(parsedate_to_datetime(msg["Date"]).timestamp() * 1000)
    except (TypeError, ValueError):
        millis = 0
    # Stable id from the message itself, so re-importing the same file never duplicates.
    stable = (msg["Message-ID"] or "").strip() or hashlib.sha256(raw).hexdigest()
    return RawMessage(
        gmail_id="eml-" + hashlib.sha1(stable.encode(), usedforsecurity=False).hexdigest()[:20],
        internal_date_ms=millis,
        headers=tuple((k, str(v)) for k, v in msg.items()),
        payload=_payload(msg),
    )
