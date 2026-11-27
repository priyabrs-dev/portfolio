"""Read-only aggregates for the dashboard. All maths happens in SQL (no pandas).

Totals cover INR only; foreign-currency card spends are counted separately because their
INR value is unknown until the statement. Category kinds decide what counts where
(see categorizer module docstring).
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

from .money import shift_month

Accounts = tuple[str, ...]  # tracked last-4 digits; empty means everything
CARD_PAYMENT = "Credit Card Payment"


def parse_accounts(text: str) -> Accounts:
    """'1234, 5678' -> ('1234', '5678'). Raises ValueError on anything but 4-digit tails."""
    tails = tuple(part.strip() for part in (text or "").split(",") if part.strip())
    if not all(re.fullmatch(r"[0-9]{4}", t) for t in tails):
        raise ValueError("FINANCE_ACCOUNTS must be comma-separated 4-digit account endings")
    return tails


def _txn(accounts: Accounts = ()) -> str:
    """Transactions with effective category (override, else automatic), kind and outflow.

    With tracked `accounts`, other accounts and cards are hidden (manual entries always
    stay), and paying a card bill becomes spending, because the card's own purchases are
    no longer counted. A manual entry's sign follows its category kind, so recategorizing
    it between income and expense does the right thing.
    """
    source, kind = "transactions", "c.kind"
    if accounts:
        # Re-validated here because the digits are inlined into SQL.
        tails = ",".join(f"'{t}'" for t in parse_accounts(",".join(accounts)))
        source = (
            "(SELECT * FROM transactions "  # noqa: S608
            f"WHERE template = 'manual' OR account_last4 IN ({tails}))"
        )
        kind = f"CASE WHEN c.name = '{CARD_PAYMENT}' THEN 'expense' ELSE c.kind END"
    return f"""
        SELECT t.*, c.id AS cat_id, c.name AS cat, {kind} AS kind, l.name AS label,
               CASE
                 WHEN t.template = 'manual' THEN
                   CASE WHEN c.kind = 'income' THEN -t.amount_minor ELSE t.amount_minor END
                 WHEN t.direction = 'debit' THEN t.amount_minor
                 ELSE -t.amount_minor
               END AS outflow
        FROM {source} t
        JOIN categories c ON c.id = COALESCE(t.override_category_id, t.category_id)
        LEFT JOIN labels l ON l.id = t.label_id
    """  # noqa: S608 - constant fragments and validated digits only


@dataclass(frozen=True)
class MonthSummary:
    month: str
    spend_minor: int
    income_minor: int
    invested_minor: int
    foreign_count: int
    count: int

    @property
    def net_minor(self) -> int:
        return self.income_minor - self.spend_minor

    @property
    def savings_rate(self) -> float | None:
        return self.net_minor / self.income_minor if self.income_minor > 0 else None


def months_available(conn: sqlite3.Connection, accounts: Accounts = ()) -> list[str]:
    rows = conn.execute(
        f"SELECT DISTINCT substr(txn_date, 1, 7) AS m FROM ({_txn(accounts)}) "  # noqa: S608
        "ORDER BY m DESC"
    )
    return [r["m"] for r in rows]


def month_summary(
    conn: sqlite3.Connection, month: str, accounts: Accounts = ()
) -> MonthSummary:
    row = conn.execute(
        f"""WITH t AS ({_txn(accounts)} WHERE substr(t.txn_date, 1, 7) = ?)
        SELECT
          COALESCE(SUM(CASE WHEN currency = 'INR' AND kind = 'expense' THEN outflow END), 0)
            AS spend,
          COALESCE(SUM(CASE WHEN currency = 'INR' AND kind = 'income' THEN -outflow END), 0)
            AS income,
          COALESCE(SUM(CASE WHEN currency = 'INR' AND kind = 'investment' THEN outflow END), 0)
            AS invested,
          COUNT(CASE WHEN currency <> 'INR' THEN 1 END) AS foreign_count,
          COUNT(*) AS n
        FROM t""",  # noqa: S608 - constant SQL fragment, values are bound
        (month,),
    ).fetchone()
    return MonthSummary(
        month=month,
        spend_minor=row["spend"],
        income_minor=row["income"],
        invested_minor=row["invested"],
        foreign_count=row["foreign_count"],
        count=row["n"],
    )


UNLABELLED = "Unlabelled"
# Group expressions are constants (never user input), so they are safe to interpolate.
_GROUP_EXPR = {"category": "cat", "label": f"COALESCE(label, '{UNLABELLED}')"}


def _kinds(invested: bool) -> str:
    """SQL list of category kinds a chart sums. Constants only."""
    return "'expense', 'investment'" if invested else "'expense'"


def by_group(
    conn: sqlite3.Connection,
    month: str,
    by: str = "category",
    *,
    invested: bool = False,
    accounts: Accounts = (),
) -> list[tuple[str, int]]:
    """Net expense (plus investments if asked) per category or label, largest first."""
    expr = _GROUP_EXPR[by]
    rows = conn.execute(
        f"""SELECT {expr} AS grp, SUM(outflow) AS total FROM ({_txn(accounts)}
            WHERE substr(t.txn_date, 1, 7) = ? AND t.currency = 'INR')
        WHERE kind IN ({_kinds(invested)})
        GROUP BY grp HAVING total > 0 ORDER BY total DESC""",  # noqa: S608
        (month,),
    )
    return [(r["grp"], r["total"]) for r in rows]


def by_category(
    conn: sqlite3.Connection, month: str, accounts: Accounts = ()
) -> list[tuple[str, int]]:
    return by_group(conn, month, "category", accounts=accounts)


def daily_grouped(
    conn: sqlite3.Connection,
    month: str,
    by: str = "category",
    *,
    invested: bool = False,
    accounts: Accounts = (),
) -> list[tuple[str, str, int]]:
    """(date, group, net amount) rows for stacked daily charts."""
    expr = _GROUP_EXPR[by]
    rows = conn.execute(
        f"""SELECT txn_date, {expr} AS grp, SUM(outflow) AS total FROM ({_txn(accounts)}
            WHERE substr(t.txn_date, 1, 7) = ? AND t.currency = 'INR')
        WHERE kind IN ({_kinds(invested)})
        GROUP BY txn_date, grp HAVING total > 0 ORDER BY txn_date""",  # noqa: S608
        (month,),
    )
    return [(r["txn_date"], r["grp"], r["total"]) for r in rows]


def daily(
    conn: sqlite3.Connection, month: str, accounts: Accounts = ()
) -> list[tuple[str, int]]:
    totals: dict[str, int] = {}
    for day, _grp, total in daily_grouped(conn, month, accounts=accounts):
        totals[day] = totals.get(day, 0) + total
    return sorted(totals.items())


def labels(conn: sqlite3.Connection) -> list[str]:
    return [r["name"] for r in conn.execute("SELECT name FROM labels ORDER BY name")]


def month_over_month(
    conn: sqlite3.Connection, month: str, n: int = 4, accounts: Accounts = ()
) -> list[MonthSummary]:
    """The selected month and the n-1 before it, oldest first."""
    return [
        month_summary(conn, shift_month(month, -i), accounts) for i in range(n - 1, -1, -1)
    ]


NO_LABEL = "__none__"  # label filter value for rows without a label
MANUAL_ACCOUNT = "manual"  # account filter value for hand-entered rows


@dataclass(frozen=True)
class LedgerFilter:
    """Column filters for the transaction table. Empty/None fields don't filter."""

    day: str = ""  # day of the selected month: "5" or "1-10"
    payee: str = ""
    account: str | None = None  # last 4 digits, or MANUAL_ACCOUNT
    min_amount: str = ""
    max_amount: str = ""
    category_id: int | None = None
    label: str | None = None  # a label name, or NO_LABEL

    def where(self) -> tuple[str, list]:
        """SQL conditions and bound values. Unreadable input matches nothing, so a typo
        is never mistaken for an unfiltered list."""
        parts: list[str] = []
        values: list = []

        def add(condition: str, *args) -> None:
            parts.append(condition)
            values.extend(args)

        if day := self.day.replace(" ", ""):
            match = re.fullmatch(r"([0-9]{1,2})(?:-([0-9]{1,2}))?", day)
            if match:
                first, last = int(match[1]), int(match[2] or match[1])
                add("CAST(substr(txn_date, 9, 2) AS INTEGER) BETWEEN ? AND ?", first, last)
            else:
                add("0")
        if payee := self.payee.strip():
            add("instr(lower(counterparty), lower(?)) > 0", payee)
        if self.account == MANUAL_ACCOUNT:
            add("template = 'manual'")
        elif self.account:
            add("template <> 'manual' AND account_last4 = ?", self.account)
        for text, op in ((self.min_amount, ">="), (self.max_amount, "<=")):
            text = text.replace(",", "").replace("₹", "").strip()
            if not text:
                continue
            if re.fullmatch(r"[0-9]{1,10}(\.[0-9]{1,2})?", text):
                whole, _, paise = text.partition(".")
                add(f"amount_minor {op} ?", int(whole) * 100 + int(paise.ljust(2, "0")))
            else:
                add("0")
        if self.category_id is not None:
            add("cat_id = ?", self.category_id)
        if self.label == NO_LABEL:
            add("label IS NULL")
        elif self.label:
            add("label = ?", self.label)
        return " AND ".join(parts) or "1", values


def ledger_accounts(
    conn: sqlite3.Connection, month: str, accounts: Accounts = ()
) -> list[sqlite3.Row]:
    """Distinct (instrument, account_last4, manual) in the month, for the account filter."""
    return conn.execute(
        f"""SELECT DISTINCT instrument, account_last4, template = 'manual' AS manual
        FROM ({_txn(accounts)}) WHERE substr(txn_date, 1, 7) = ?
        ORDER BY manual, instrument, account_last4""",  # noqa: S608
        (month,),
    ).fetchall()


def ledger(
    conn: sqlite3.Connection,
    month: str,
    page: int = 0,
    page_size: int = 25,
    accounts: Accounts = (),
    filters: LedgerFilter | None = None,
) -> tuple[list[sqlite3.Row], int]:
    condition, values = (filters or LedgerFilter()).where()
    source = (
        f"SELECT * FROM ({_txn(accounts)} WHERE substr(t.txn_date, 1, 7) = ?) "  # noqa: S608
        f"WHERE {condition}"
    )
    params = (month, *values)
    total = conn.execute(f"SELECT COUNT(*) FROM ({source})", params).fetchone()[0]  # noqa: S608
    rows = conn.execute(
        f"{source} ORDER BY txn_date DESC, txn_time DESC, id DESC LIMIT ? OFFSET ?",
        (*params, page_size, max(page, 0) * page_size),
    ).fetchall()
    return rows, total


def categories(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    return conn.execute("SELECT id, name, kind FROM categories ORDER BY sort, name").fetchall()


def unparsed(conn: sqlite3.Connection, month: str) -> list[sqlite3.Row]:
    """Alerts in this month (IST) that were not turned into transactions, OTPs excluded."""
    return conn.execute(
        """SELECT gmail_id, status, reason, received_at FROM ingest_log
        WHERE status IN ('unparsed', 'error', 'skipped_unauth')
          AND strftime('%Y-%m', received_at, '+330 minutes') = ?
        ORDER BY received_at DESC""",
        (month,),
    ).fetchall()


def last_run(conn: sqlite3.Connection) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM sync_runs ORDER BY id DESC LIMIT 1").fetchone()


def is_month_reviewed(conn: sqlite3.Connection, month: str) -> str | None:
    row = conn.execute(
        "SELECT reviewed_at FROM month_reviews WHERE month = ?", (month,)
    ).fetchone()
    return row["reviewed_at"] if row else None
