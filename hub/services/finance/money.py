"""Amounts as integer minor units (paise), IST dates, and display formatting."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

# India has no DST, so a fixed offset avoids depending on tzdata in the slim image.
IST = timezone(timedelta(hours=5, minutes=30), "IST")

_CURRENCY_ALIASES = {"RS": "INR", "RS.": "INR", "INR": "INR", "₹": "INR"}
MAX_AMOUNT_MINOR = 100_000_000_000  # ₹1,000,000,000; anything larger is a parse error

_DATE_FORMATS = (
    "%d-%m-%y",
    "%d-%m-%Y",
    "%d/%m/%y",
    "%d/%m/%Y",
    "%d.%m.%y",
    "%d.%m.%Y",
    "%Y-%m-%d",
    "%d %b %Y",
    "%d %b, %Y",
    "%d-%b-%Y",
    "%d-%b-%y",
    "%d %B %Y",
    "%d %B, %Y",
    "%b %d, %Y",
)


def normalize_currency(token: str) -> str:
    token = token.strip().upper()
    return _CURRENCY_ALIASES.get(token, token)


def to_minor(amount: str) -> int | None:
    """'1,23,456.78' -> 12345678. None if malformed, zero, negative or absurd."""
    try:
        value = Decimal(amount.replace(",", "").strip())
    except InvalidOperation:
        return None
    minor = int((value * 100).quantize(Decimal(1)))
    if minor <= 0 or minor >= MAX_AMOUNT_MINOR or value != value.quantize(Decimal("0.01")):
        return None
    return minor


def parse_date(text: str) -> date | None:
    cleaned = " ".join(text.replace(",", ", ").split()).replace(" ,", ",").strip()
    for candidate in {text.strip(), cleaned}:
        for fmt in _DATE_FORMATS:
            try:
                return datetime.strptime(candidate, fmt).date()  # noqa: DTZ007 - naive date only
            except ValueError:
                continue
    return None


def received_utc(internal_date_ms: int) -> datetime:
    return datetime.fromtimestamp(internal_date_ms / 1000, tz=UTC)


def utc_iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def format_inr(minor: int, *, decimals: bool = False) -> str:
    """Indian digit grouping: 12345678 paise -> '₹1,23,456' (or '₹1,23,456.78')."""
    sign = "-" if minor < 0 else ""
    rupees, paise = divmod(abs(minor), 100)
    if not decimals and paise >= 50:
        rupees += 1
    digits = str(rupees)
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join(groups) + "," + tail
    suffix = f".{paise:02d}" if decimals else ""
    return f"{sign}₹{digits}{suffix}"


def shift_month(month: str, delta: int) -> str:
    """'2026-01', -1 -> '2025-12'."""
    year, mon = map(int, month.split("-"))
    index = year * 12 + (mon - 1) + delta
    return f"{index // 12:04d}-{index % 12 + 1:02d}"
