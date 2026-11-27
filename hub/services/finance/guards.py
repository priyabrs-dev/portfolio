"""Gatekeepers that run before any parsing: sender authentication and OTP rejection."""

from __future__ import annotations

import re
from email.utils import parseaddr

# Only the topmost Authentication-Results added by Gmail's own MX is trusted. Anyone can
# put an Authentication-Results header in a message they send, so later ones are ignored.
TRUSTED_AUTHSERV_ID = "mx.google.com"

_RESULT_RE = re.compile(r"\b(dkim|dmarc|spf)=(\w+)([^;]*)", re.IGNORECASE)
_PROP_RE = re.compile(r"\b(header\.[a-z]+|smtp\.mailfrom)=@?([^\s;]+)", re.IGNORECASE)

_OTP_WORDS = (
    r"otp|one[-\s]?time[-\s]?pass(?:word|code)|verification\s+code|security\s+code"
    r"|passcode|2fa\s+code"
)
_SUBJECT_RE = re.compile(
    rf"\b(?:{_OTP_WORDS}|password\s+reset|reset\s+(?:your\s+)?password"
    r"|pin\s+(?:change|reset|generation|generated))\b",
    re.IGNORECASE,
)
# An OTP word *near* a standalone 4-8 digit code, in either order. A footer such as
# "never share your OTP" alone does not match, so real transaction alerts survive.
_BODY_RE = re.compile(
    rf"\b(?:{_OTP_WORDS})\b\W+(?:[a-z.]+\W+){{0,6}}?\d{{4,8}}\b"
    rf"|\b\d{{4,8}}\b\W+(?:[a-z.]+\W+){{0,4}}?(?:{_OTP_WORDS})\b",
    re.IGNORECASE,
)


def domain_of(address_header: str) -> str:
    _, addr = parseaddr(address_header)
    return addr.rpartition("@")[2].lower().strip(">")


def _domain_allowed(domain: str, allowed: tuple[str, ...]) -> bool:
    domain = domain.lower().lstrip("@")
    if "@" in domain:
        domain = domain.rpartition("@")[2]
    return any(domain == d or domain.endswith("." + d) for d in allowed)


def sender_authenticated(
    auth_results: list[str], from_header: str, allowed: tuple[str, ...]
) -> bool:
    """True when Gmail saw DMARC pass, or an aligned DKIM pass, for an allowed domain."""
    if not _domain_allowed(domain_of(from_header), allowed):
        return False
    trusted = next(
        (h for h in auth_results if h.strip().lower().startswith(TRUSTED_AUTHSERV_ID)), None
    )
    if trusted is None:
        return False
    for method, result, rest in _RESULT_RE.findall(trusted):
        if result.lower() != "pass":
            continue
        props = {k.lower(): v for k, v in _PROP_RE.findall(rest)}
        if method.lower() == "dmarc" and _domain_allowed(props.get("header.from", ""), allowed):
            return True
        if method.lower() == "dkim":
            signer = props.get("header.d") or props.get("header.i", "")
            if _domain_allowed(signer, allowed):
                return True
    return False


def looks_like_otp(subject: str, text: str) -> bool:
    return bool(_SUBJECT_RE.search(subject or "") or _BODY_RE.search(text or ""))
