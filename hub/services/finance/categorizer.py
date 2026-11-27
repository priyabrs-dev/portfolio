"""Rule-based merchant categorizer.

Rules match the normalized counterparty on word boundaries ("OLA" never matches
"MOTOROLA"). Precedence: user rules, then higher priority, then the longest pattern
("AMAZON PRIME" beats "AMAZON", "SWIGGY INSTAMART" beats "SWIGGY").

Category kinds drive the dashboard maths:
  expense    counts toward spending (credits in an expense category are refunds and net off)
  income     counts toward income
  investment shown separately; counts as savings, not spending
  transfer   excluded from totals (credit-card bill payments, moves between own accounts)
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache

from .models import ParsedTxn

SEED_CATEGORIES: tuple[tuple[str, str], ...] = (
    ("Food & Dining", "expense"),
    ("Groceries", "expense"),
    ("Shopping", "expense"),
    ("Transit & Travel", "expense"),
    ("Utilities & Bills", "expense"),
    ("Subscriptions & Media", "expense"),
    ("Healthcare", "expense"),
    ("Refunds", "expense"),
    ("Miscellaneous", "expense"),
    ("Income", "income"),
    ("Investments", "investment"),
    ("Credit Card Payment", "transfer"),
    ("Transfers", "transfer"),
)
CATEGORY_KINDS = dict(SEED_CATEGORIES)
DEFAULT_DEBIT = "Miscellaneous"
DEFAULT_CREDIT = "Income"
DEFAULT_REFUND = "Refunds"

SEED_PRIORITY = 100
TRANSFER_PRIORITY = 200  # bill payments must win over e.g. "HDFC" merchant words
USER_PRIORITY = 1000

_SEED_WORDS: dict[str, tuple[str, ...]] = {
    "Food & Dining": (
        "SWIGGY", "ZOMATO", "STARBUCKS", "MCDONALDS", "MC DONALDS", "DOMINOS", "KFC",
        "BURGER KING", "PIZZA HUT", "SUBWAY", "CHAAYOS", "EATCLUB", "CAFE", "RESTAURANT",
        "BAKERY",
    ),
    "Groceries": (
        "BLINKIT", "ZEPTO", "INSTAMART", "SWIGGY INSTAMART", "BIGBASKET", "BIG BASKET",
        "DMART", "AVENUE SUPERMARTS", "RELIANCE FRESH", "RELIANCE SMART", "MORE RETAIL",
        "NATURES BASKET", "SUPERMARKET", "JIOMART",
    ),
    "Shopping": (
        "AMAZON", "FLIPKART", "MYNTRA", "AJIO", "ZARA", "NYKAA", "MEESHO", "DECATHLON",
        "IKEA", "CROMA", "RELIANCE DIGITAL", "TATA CLIQ", "LIFESTYLE", "WESTSIDE",
    ),
    "Transit & Travel": (
        "UBER", "OLA", "OLA CABS", "RAPIDO", "IRCTC", "MAKEMYTRIP", "GOIBIBO", "CLEARTRIP",
        "REDBUS", "INDIGO", "AIR INDIA", "AKASA", "HPCL", "IOCL", "BPCL", "INDIAN OIL",
        "BHARAT PETROLEUM", "HINDUSTAN PETROLEUM", "SHELL", "FASTAG", "METRO",
    ),
    "Utilities & Bills": (
        "BESCOM", "ADANI ELECTRICITY", "TATA POWER", "ELECTRICITY", "AIRTEL", "JIO",
        "VODAFONE", "VODAFONE IDEA", "BSNL", "BROADBAND", "ACT FIBERNET", "HATHWAY",
        "MAHANAGAR GAS", "INDRAPRASTHA GAS", "WATER", "BBPS",
    ),
    "Subscriptions & Media": (
        "NETFLIX", "SPOTIFY", "PRIME VIDEO", "AMAZON PRIME", "YOUTUBE", "YOUTUBE PREMIUM",
        "GOOGLE PLAY", "APPLE", "APPLE.COM/BILL", "HOTSTAR", "JIOHOTSTAR", "JIO HOTSTAR",
        "DISNEY", "SONYLIV", "ZEE5", "AUDIBLE",
    ),
    "Investments": (
        "ZERODHA", "GROWW", "KUVERA", "UPSTOX", "COIN BY ZERODHA", "INDIAN CLEARING CORP",
        "ICCL", "NSE CLEARING", "BSE", "MUTUAL FUND", "SIP", "NPS", "PPF",
    ),
    "Healthcare": (
        "APOLLO", "NETMEDS", "1MG", "TATA 1MG", "PHARMEASY", "MEDPLUS", "HOSPITAL",
        "CLINIC", "PHARMACY", "DIAGNOSTIC", "DIAGNOSTICS",
    ),
}
_TRANSFER_WORDS: dict[str, tuple[str, ...]] = {
    "Credit Card Payment": (
        "CREDIT CARD", "CC PAYMENT", "CC BILL", "CRED", "CRED CLUB", "CREDCLUB",
        "HDFC BANK CREDIT CARD", "CARD PAYMENT",
    ),
    "Transfers": ("SELF", "OWN ACCOUNT", "SELF TRANSFER"),
}


@dataclass(frozen=True)
class Rule:
    pattern: str  # normalized
    match_type: str  # word | exact | vpa
    category: str
    priority: int
    source: str  # seed | user


def normalize_merchant(text: str) -> str:
    """Upper-case, drop apostrophes and payment-rail prefixes, keep @ . & / for VPAs."""
    text = text.upper().replace("'", "").replace("’", "")
    text = re.sub(r"[^A-Z0-9@.&/ ]+", " ", text)
    text = re.sub(r"^(?:UPI|POS|ECOM|NEFT|IMPS|RTGS|ACH|NACH|BIL|ONL)[ /]+", "", text.strip())
    return " ".join(text.split())


def seed_rules() -> list[Rule]:
    rules = [
        Rule(normalize_merchant(w), "word", cat, SEED_PRIORITY, "seed")
        for cat, words in _SEED_WORDS.items()
        for w in words
    ]
    rules += [
        Rule(normalize_merchant(w), "word", cat, TRANSFER_PRIORITY, "seed")
        for cat, words in _TRANSFER_WORDS.items()
        for w in words
    ]
    return rules


@lru_cache(maxsize=512)
def _word_re(pattern: str) -> re.Pattern:
    return re.compile(rf"(?<![A-Z0-9]){re.escape(pattern)}(?![A-Z0-9])")


def _matches(rule: Rule, name: str) -> bool:
    if rule.match_type == "exact":
        return name == rule.pattern
    if rule.match_type == "vpa":
        return any(tok.partition("@")[0] == rule.pattern for tok in name.split() if "@" in tok)
    return bool(_word_re(rule.pattern).search(name))


def sort_rules(rules: list[Rule]) -> list[Rule]:
    return sorted(
        rules,
        key=lambda r: (r.source != "user", -r.priority, -len(r.pattern), r.pattern),
    )


def categorize(txn: ParsedTxn, rules: list[Rule]) -> str:
    """`rules` must already be ordered by `sort_rules`."""
    name = normalize_merchant(txn.counterparty)
    for rule in rules:
        if _matches(rule, name):
            return rule.category
    if txn.direction == "debit":
        return DEFAULT_DEBIT
    return DEFAULT_REFUND if txn.template.endswith("refund") else DEFAULT_CREDIT
