"""Plain data carriers shared by the parsing pipeline, storage and the sync worker."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

Direction = Literal["debit", "credit"]
Instrument = Literal["account", "card"]
Status = Literal["parsed", "skipped_otp", "skipped_unauth", "skipped_info", "unparsed", "error"]


@dataclass(frozen=True)
class RawMessage:
    """One Gmail API message (`format=full`). Never persisted."""

    gmail_id: str
    internal_date_ms: int
    headers: tuple[tuple[str, str], ...]  # in message order, top header first
    payload: dict = field(repr=False)

    def header(self, name: str) -> str:
        """First value of a header (case-insensitive), or ''."""
        name = name.lower()
        return next((v for k, v in self.headers if k.lower() == name), "")

    def header_all(self, name: str) -> list[str]:
        name = name.lower()
        return [v for k, v in self.headers if k.lower() == name]


@dataclass(frozen=True)
class ParsedTxn:
    template: str
    direction: Direction
    amount_minor: int  # paise / cents; always > 0
    currency: str
    instrument: Instrument
    account_last4: str | None
    counterparty: str  # normalized + masked, <= 64 chars
    txn_date: str  # YYYY-MM-DD (IST)
    txn_time: str | None = None  # HH:MM[:SS]


@dataclass(frozen=True)
class Outcome:
    """Result of processing one message. Carries no email content, only parsed fields."""

    gmail_id: str
    status: Status
    received_at: str  # UTC ISO-8601
    bank: str | None = None
    parser_version: int | None = None
    txn: ParsedTxn | None = None
    category: str | None = None
    reason: str | None = None  # short machine-ish reason; never message text
    # Further alerts found in the same mail (a digest), as (txn, category), reading order.
    extra: tuple[tuple[ParsedTxn, str], ...] = ()
