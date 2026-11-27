"""Shared building blocks for bank alert parsers."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Protocol

from ..models import Direction, Instrument, ParsedTxn
from ..money import normalize_currency, parse_date, to_minor
from ..sanitizer import clean_counterparty

# Reusable regex fragments. Patterns run on sanitized, whitespace-normalized text.
AMOUNT = r"(?P<cur>Rs\.?|INR|₹|USD|EUR|GBP|AED|SGD)\s?(?P<amt>\d[\d,]*(?:\.\d{1,2})?)"
TAIL = r"(?:(?:ending(?:\s+(?:with|in))?|no\.?|number)\s+)?(?:\*+|X+|x+)?(?P<tail>\d{4})"
_MONTHS = r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)[a-z]*"
DATE = (
    r"(?P<date>\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}"
    rf"|\d{{1,2}}[ -]{_MONTHS},?[ -]\d{{2,4}}"
    r"|\d{4}-\d{2}-\d{2})"
)
TIME = r"(?:(?:\s+at|\s*:|\s)\s*(?P<time>\d{1,2}:\d{2}(?::\d{2})?))?"
# Counterparty: lazy, bounded, and stopped by the following " on <date>".
PARTY = r"(?P<party>[^\s].{0,79}?)"


@dataclass(frozen=True)
class Template:
    name: str
    pattern: re.Pattern
    direction: Direction
    instrument: Instrument


def template(name: str, regex: str, direction: Direction, instrument: Instrument) -> Template:
    return Template(name, re.compile(regex, re.IGNORECASE), direction, instrument)


class BankParser(Protocol):
    bank: str
    version: int
    senders: tuple[str, ...]  # exact From addresses used in the Gmail query
    domains: tuple[str, ...]  # domains accepted for From + DKIM/DMARC
    noise: tuple[re.Pattern, ...]  # known mails that are not transactions

    def parse(self, text: str, received: date) -> ParsedTxn | None: ...

    def parse_all(self, text: str, received: date) -> list[ParsedTxn] | None: ...


def build_txn(tpl: Template, match: re.Match, received: date) -> ParsedTxn | None:
    """Validate every captured field; any doubt means None (default-deny)."""
    groups = match.groupdict()
    amount = to_minor(groups["amt"])
    when = parse_date(groups["date"])
    # Templates name the payee as `party`, or as `name` (preferred) / masked `vpa`.
    party = clean_counterparty(
        groups.get("party") or groups.get("name") or groups.get("vpa") or ""
    )
    tail = groups.get("tail")
    if amount is None or when is None or not party:
        return None
    # Bank alerts arrive minutes after the transaction; reject impossible dates.
    if when > received + timedelta(days=1) or when < received - timedelta(days=400):
        return None
    if tail is not None and not re.fullmatch(r"\d{4}", tail):
        return None
    if re.search(r"\botp\b", party, re.IGNORECASE):
        return None
    time = groups.get("time")
    if time and len(time) == 4:  # "9:05" -> "09:05"
        time = "0" + time
    return ParsedTxn(
        template=tpl.name,
        direction=tpl.direction,
        amount_minor=amount,
        currency=normalize_currency(groups["cur"]),
        instrument=tpl.instrument,
        account_last4=tail,
        counterparty=party,
        txn_date=when.isoformat(),
        txn_time=time or None,
    )
