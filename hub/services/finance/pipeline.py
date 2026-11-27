"""Process one Gmail message into an Outcome, default-deny.

Order matters:
  1. a parser must exist for the From domain
  2. Gmail must have authenticated the sender (DMARC, or aligned DKIM)
  3. OTP / auth-code mails are dropped before any parsing
  4. the text is sanitized (balances, long numbers, phone VPAs removed); known
     non-transaction notices (declined-payment checks, security settings) are skipped
  5. strict templates must match and every captured field must validate. A mail may hold
     several alerts: all are parsed, and if any one fails the whole mail is unparsed
     rather than partly counted.
Anything that fails is recorded by message id + reason only; no email text is kept.
"""

from __future__ import annotations

from .categorizer import Rule, categorize
from .guards import domain_of, looks_like_otp, sender_authenticated
from .mime import extract_text
from .models import Outcome, RawMessage
from .money import IST, received_utc, utc_iso
from .parsers import PARSERS, parser_for_domain
from .parsers.base import BankParser
from .sanitizer import sanitize


def process(
    raw: RawMessage, rules: list[Rule], parsers: tuple[BankParser, ...] = PARSERS
) -> Outcome:
    received = received_utc(raw.internal_date_ms)
    base = {"gmail_id": raw.gmail_id, "received_at": utc_iso(received)}
    try:
        from_header = raw.header("From")
        parser = parser_for_domain(domain_of(from_header), parsers)
        if parser is None:
            return Outcome(status="unparsed", reason="no parser for sender", **base)
        meta = {"bank": parser.bank, "parser_version": parser.version}
        if not sender_authenticated(
            raw.header_all("Authentication-Results"), from_header, parser.domains
        ):
            return Outcome(
                status="skipped_unauth", reason="sender not authenticated", **base, **meta
            )
        text = extract_text(raw.payload)
        if looks_like_otp(raw.header("Subject"), text):
            return Outcome(status="skipped_otp", reason="otp or auth code", **base, **meta)
        clean = sanitize(text)
        if any(p.search(clean) for p in parser.noise):
            return Outcome(status="skipped_info", reason="not a transaction", **base, **meta)
        txns = parser.parse_all(clean, received.astimezone(IST).date())
        if not txns:
            return Outcome(status="unparsed", reason="no template matched", **base, **meta)
        first, *rest = txns
        return Outcome(
            status="parsed",
            txn=first,
            category=categorize(first, rules),
            extra=tuple((t, categorize(t, rules)) for t in rest),
            **base,
            **meta,
        )
    except Exception as exc:  # noqa: BLE001 - one bad mail must not stop a sync run
        # Exception messages can quote content; keep only the type.
        return Outcome(status="error", reason=type(exc).__name__, **base)
