"""PII redaction applied to alert text before parsing and to every stored counterparty."""

from __future__ import annotations

import re

# "Avl bal: Rs 12,345.67", "Available Balance INR 1,000", "A/c balance is Rs.500"
_BALANCE_RE = re.compile(
    r"\b(?:avl\.?|available|a/c|account|ledger|closing)?\s*bal(?:ance)?\.?"
    r"(?:\s+(?:is|of|as\s+on\s+\S+))?\s*[:\-]?\s*(?:rs\.?|inr|₹)?\s*-?\d[\d,]*(?:\.\d+)?",
    re.IGNORECASE,
)
# Phone-number UPI handles: 9876543210@ybl -> ******3210@ybl
_PHONE_VPA_RE = re.compile(r"\b(?:\+?91)?(\d{6})(\d{4})@([a-z][a-z0-9.\-]*)", re.IGNORECASE)
# Card / account / reference numbers: a contiguous 9-19 digit run, or card-style groups of
# four. Never touches decimals ("123456789.00") or dates ("12-10-24").
_LONG_DIGITS_RE = re.compile(
    r"(?<!\d)(?<!\d[.,-])(?:\d{9,19}|\d{4}(?:[ -]\d{4}){2,3}(?:[ -]\d{1,3})?)(?!\d|[.,]\d)"
)

MAX_COUNTERPARTY = 64


def _mask_long(match: re.Match) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    return "XX" + digits[-4:]


def sanitize(text: str) -> str:
    text = _BALANCE_RE.sub(" ", text)
    text = _PHONE_VPA_RE.sub(lambda m: f"******{m.group(2)}@{m.group(3)}", text)
    text = _LONG_DIGITS_RE.sub(_mask_long, text)
    return " ".join(text.split())


def clean_counterparty(raw: str) -> str:
    cp = sanitize(raw).strip(" .,:;-")
    return cp[:MAX_COUNTERPARTY].rstrip()
