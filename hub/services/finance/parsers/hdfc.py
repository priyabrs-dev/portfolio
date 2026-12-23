"""HDFC Bank alert templates.

The wording below follows HDFC's InstaAlert emails as commonly seen. It MUST be checked
against real samples (see docs/finance.md) before trusting the numbers: anything that
does not match a template exactly is logged as `unparsed`, never guessed.
Bump `version` whenever a template changes so re-processed rows are traceable.
"""

from __future__ import annotations

import re
from dataclasses import replace
from datetime import date

from ..models import ParsedTxn
from .base import AMOUNT, DATE, PARTY, TAIL, TIME, build_txn, template

_ACCOUNT = r"(?:your\s+)?(?:HDFC\s+Bank\s+)?(?:account|a/c|acct)\.?\s+"
_CARD = r"(?:your\s+)?HDFC\s+Bank\s+(?:(?:Credit|Debit|RuPay\s+Credit)\s+)?Card\s+"
_IS = r"(?:has\s+been|is|was)\s+(?:successfully\s+)?"

# UPI alerts (2026 wording). HDFC pre-masks the VPA and puts the payee name in brackets.
# HDFC's mask length varies (seen up to ~31 asterisks). All values below are made up.
#   Rs.12.00 is debited from your account ending 1234 towards VPA *****ab12@bank (NAME) on 01-01-26.
# Sent from the RuPay credit card:
#   Rs.100.00 has been debited from your RuPay Credit Card (ending 5678) Paid to ***cdef@bank
#   Date: 01-01-26
# Incoming UPI:
#   Rs.200.00 has been successfully credited to your HDFC Bank account ending in 1234.
#   Transaction Details: a. Date: 01-01-26 b. Sender: NAME (VPA: ***3456@bank)
_VPA_NAME = r"(?:(?P<vpa>\*{0,40}[\w.\-]{1,40}@[a-z0-9]{2,20})\s*)?(?:\((?P<name>[^)]{1,60})\))?"

TEMPLATES = (
    template(
        "hdfc.upi_debit",
        rf"{AMOUNT}\s+{_IS}debited\s+from\s+{_ACCOUNT}{TAIL}\s+towards\s+VPA\s+{_VPA_NAME}"
        rf"\s*on\s+{DATE}",
        "debit",
        "account",
    ),
    template(
        "hdfc.upi_card_debit",
        rf"{AMOUNT}\s+{_IS}debited\s+from\s+your\s+(?:RuPay\s+)?(?:Credit\s+)?Card\s+"
        rf"\(ending\s+{TAIL}\)\s+Paid\s+to\s+{_VPA_NAME}\s+Date:\s*{DATE}",
        "debit",
        "card",
    ),
    template(
        "hdfc.upi_credit",
        rf"{AMOUNT}\s+{_IS}credited\s+to\s+your\s+HDFC\s+Bank\s+account\s+{TAIL}\W.{{0,80}}?"
        rf"Date:\s*{DATE}.{{0,40}}?Sender:\s*(?P<name>[^()]{{1,60}}?)\s*\(VPA:\s*"
        r"(?P<vpa>[^)\s]{1,60})\)",
        "credit",
        "account",
    ),
    # Thank you for using your HDFC Bank Credit Card ending 1234 for Rs 1,250.00 at AMAZON
    # on 12-10-2024 10:15:30.
    template(
        "hdfc.card_spend",
        rf"using\s+{_CARD}{TAIL}\s+for\s+{AMOUNT}\s+at\s+{PARTY}\s+on\s+{DATE}{TIME}",
        "debit",
        "card",
    ),
    # An amount of INR 1,250.00 has been spent on your HDFC Bank Card ending 1234 at AMAZON
    # on 12-10-2024.
    template(
        "hdfc.card_spent",
        rf"amount\s+of\s+{AMOUNT}\s+{_IS}spent\s+on\s+{_CARD}{TAIL}\s+at\s+{PARTY}"
        rf"\s+on\s+{DATE}{TIME}",
        "debit",
        "card",
    ),
    # Thank you for using your HDFC Bank Credit Card ending in 1234.You made a transaction of
    # Rs. 250.00 at PAY*SWIGGY FOOD on 12-10-2026 10:15:30. Authorization code: ...
    template(
        "hdfc.card_transaction",
        rf"using\s+{_CARD}{TAIL}\W*You\s+made\s+a\s+transaction\s+of\s+{AMOUNT}\s+at\s+"
        rf"{PARTY}\s+on\s+{DATE}{TIME}",
        "debit",
        "card",
    ),
    # Your Example Play bill, set up through E-mandate (Auto payment), has been successfully
    # paid using your HDFC Bank Credit Card ending 1234. Transaction Details: Amount: INR 99.00
    # Date: 12/10/2026 Mandate ID: ...
    template(
        "hdfc.emandate_paid",
        rf"Your\s+{PARTY}\s+bill,?\s+set\s+up\s+through\s+e-?mandate\s+\(auto\s+payment\),?\s+"
        rf"{_IS}paid\s+using\s+{_CARD}{TAIL}\W.{{0,40}}?Amount:\s*{AMOUNT}\s+Date:\s*{DATE}",
        "debit",
        "card",
    ),
    # Rs.1250.00 is debited from your HDFC Bank Credit Card ending 1234 towards AMAZON
    # on 12 Oct, 2024 at 10:15:30.
    template(
        "hdfc.card_debit",
        rf"{AMOUNT}\s+{_IS}debited\s+from\s+{_CARD}{TAIL}\s+(?:towards|at)\s+{PARTY}"
        rf"\s+on\s+{DATE}{TIME}",
        "debit",
        "card",
    ),
    # Rs.499.00 has been credited/refunded/reversed to your HDFC Bank Credit Card ending 1234
    # from AMAZON on 14-10-2024.
    template(
        "hdfc.card_refund",
        rf"{AMOUNT}\s+{_IS}(?:credited|refunded|reversed)\s+(?:to|on|in)\s+{_CARD}{TAIL}"
        rf"\s+(?:from|by|towards)\s+{PARTY}\s+on\s+{DATE}",
        "credit",
        "card",
    ),
    # Rs. 10000.00 has been debited from your HDFC Bank account ending 1234 to ACME on 01-10-24.
    template(
        "hdfc.account_debit",
        rf"{AMOUNT}\s+{_IS}debited\s+from\s+{_ACCOUNT}{TAIL}\s+(?:to|towards|for)\s+{PARTY}"
        rf"\s+on\s+{DATE}",
        "debit",
        "account",
    ),
    # Rs. 50000.00 has been credited to account XX1234 on 01-10-24 by NEFT ACME CORP.
    template(
        "hdfc.account_credit",
        rf"{AMOUNT}\s+{_IS}credited\s+to\s+{_ACCOUNT}{TAIL}\s+on\s+{DATE}{TIME}"
        rf"\s+(?:by|from|towards)\s+(?P<party>[^\s][^.]{{0,79}}?)"
        r"(?=\.(?:\s|$)|\s+(?:Your|If|Warm|Thank|Please|Not\s+you|Call)\b|$)",
        "credit",
        "account",
    ),
)


# Real HDFC mails that are not transactions. Matching these marks them `skipped_info`
# instead of cluttering the dashboard's "not recognised" list.
NOISE = tuple(
    re.compile(p, re.IGNORECASE)
    for p in (
        r"recent declined transaction",
        r"verify and confirm a recent",
        r"(?:biometric|fingerprint|face id) authentication has been (?:enabled|disabled)",
        r"has been (?:successfully )?(?:registered|activated|deactivated|enabled|disabled) for",
        r"alert (?:preferences|settings) (?:have|has) been",
        # Future-dated, not a spend yet: the real debit gets its own alert when it happens.
        r"upcoming e-?mandate",
        r"modified card usage settings",
    )
)

_VPA_PREFIX = re.compile(r"^VPA\s+", re.IGNORECASE)
_MANDATE_TAIL = re.compile(r"\s*(?:/\S+)?\s+with\s+UMRN\b.*$", re.IGNORECASE)


def tidy_counterparty(party: str) -> str:
    """Prefer the human name HDFC puts in brackets; drop mandate noise (UMRN refs)."""
    party = _VPA_PREFIX.sub("", party).strip()
    party = _MANDATE_TAIL.sub("", party).strip()
    return party


class HdfcParser:
    bank = "HDFC"
    version = 4
    noise = NOISE
    senders = ("alerts@hdfcbank.bank.in", "alerts@hdfcbank.net")
    domains = ("hdfcbank.bank.in", "hdfcbank.net", "hdfcbank.com")

    def parse_all(self, text: str, received: date) -> list[ParsedTxn] | None:
        """Every alert in the text, in reading order (a mail may hold several).

        All-or-nothing: if any alert-shaped match fails validation the whole mail is
        reported as unparsed rather than silently dropping one of its transactions.
        Overlapping matches (two templates hitting the same sentence) count once; the
        earlier start wins, then template order.
        """
        found: list[tuple[int, int, int, re.Match]] = []
        for rank, tpl in enumerate(TEMPLATES):
            for match in tpl.pattern.finditer(text):
                found.append((match.start(), rank, match.end(), match))
        found.sort(key=lambda f: (f[0], f[1]))
        txns: list[ParsedTxn] = []
        last_end = -1
        for start, rank, end, match in found:
            if start < last_end:
                continue
            txn = build_txn(TEMPLATES[rank], match, received)
            if txn is None:
                return None
            txns.append(replace(txn, counterparty=tidy_counterparty(txn.counterparty)))
            last_end = end
        return txns or None

    def parse(self, text: str, received: date) -> ParsedTxn | None:
        txns = self.parse_all(text, received)
        return txns[0] if txns else None
