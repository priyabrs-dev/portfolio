"""Bank alert parsers. Add a bank by writing a `BankParser` and listing it in PARSERS."""

from __future__ import annotations

from .base import BankParser
from .hdfc import HdfcParser

PARSERS: tuple[BankParser, ...] = (HdfcParser(),)


def parser_for_domain(domain: str, parsers: tuple[BankParser, ...] = PARSERS) -> BankParser | None:
    domain = domain.lower()
    for parser in parsers:
        if any(domain == d or domain.endswith("." + d) for d in parser.domains):
            return parser
    return None


def all_senders(parsers: tuple[BankParser, ...] = PARSERS) -> tuple[str, ...]:
    return tuple(s for p in parsers for s in p.senders)
