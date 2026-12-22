"""Synthetic data for the public finance demo (/tools/finance-demo/).

Every payee, amount and account number here is invented. The demo DB is a separate,
throwaway SQLite file in the temp dir (the hub container's only writable path), rebuilt
once a month so its dates stay current. It never touches the real finance DB, which is
why this is the one place outside the sync CLI that runs `db.migrate()`.
"""

from __future__ import annotations

import os
import random
import tempfile
import threading
from calendar import monthrange
from datetime import date
from pathlib import Path

from . import db

MONTHS = 4
ACCOUNT = "4821"  # made up
CARD = "7316"  # made up

_build_lock = threading.Lock()

# (category, payees, (min, max) rupees, visits per month, on card?)
_SPENDING: tuple[tuple[str, tuple[str, ...], tuple[int, int], int, bool], ...] = (
    ("Food & Dining", ("Corner Cafe", "Spice Route Kitchen", "Noodle Bar", "Bakehouse"),
     (180, 950), 14, True),
    ("Groceries", ("Fresh Basket", "Green Leaf Grocers", "Daily Mart"), (600, 3200), 6, False),
    ("Shopping", ("Urban Threads", "Gadget Hub", "Book Nook"), (900, 5200), 3, True),
    ("Transit & Travel", ("Metro Card Recharge", "City Cabs", "Fuel Point"), (90, 1400), 9, False),
    ("Healthcare", ("Wellness Pharmacy",), (250, 1800), 1, False),
)
# (category, payee, rupees, day of month)
_MONTHLY: tuple[tuple[str, str, int, int], ...] = (
    ("Income", "Acme Analytics Payroll", 142000, 1),
    ("Miscellaneous", "Flat Rent", 28000, 2),
    ("Investments", "Index Fund SIP", 15000, 5),
    ("Utilities & Bills", "Power Company", 2100, 8),
    ("Utilities & Bills", "FiberNet Internet", 999, 10),
    ("Subscriptions & Media", "StreamBox", 649, 12),
    ("Subscriptions & Media", "Music Plus", 119, 15),
)


def demo_db_path(today: date) -> Path:
    return Path(tempfile.gettempdir()) / f"finance-demo-{today:%Y-%m}.db"


def ensure_demo_db(today: date) -> Path:
    """Return this month's demo DB, building it on first use (atomic, thread-safe)."""
    path = demo_db_path(today)
    if path.exists():
        return path
    with _build_lock:
        if not path.exists():
            tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
            tmp.unlink(missing_ok=True)
            build_demo_db(tmp, today)
            os.replace(tmp, path)  # atomic across workers
    return path


def _months(today: date) -> list[date]:
    firsts, year, month = [], today.year, today.month
    for _ in range(MONTHS):
        firsts.append(date(year, month, 1))
        year, month = (year, month - 1) if month > 1 else (year - 1, 12)
    return firsts[::-1]


def build_demo_db(path: Path, today: date) -> None:
    rng = random.Random(f"demo-{today:%Y-%m}")  # noqa: S311  (fake data, not security)
    with db.connect(path, create=True) as conn:
        db.migrate(conn)
        ids = db.category_ids(conn)
        with db.write_txn(conn):
            labels = {
                name: conn.execute("INSERT INTO labels (name) VALUES (?)", (name,)).lastrowid
                for name in ("Home", "Weekend trip")
            }
            rows = []

            def add(day: date, category: str, payee: str, rupees: int, card: bool, label=None):
                credit = category == "Income"
                rows.append((
                    f"demo-{len(rows)}", day.isoformat(), f"{day.isoformat()}T06:30:00Z",
                    "credit" if credit else "debit", rupees * 100 + rng.choice((0, 0, 50)),
                    "card" if card else "account", CARD if card else ACCOUNT, payee,
                    ids[category], labels.get(label),
                ))

            for index, first in enumerate(_months(today)):
                last_day = monthrange(first.year, first.month)[1]
                if (first.year, first.month) == (today.year, today.month):
                    last_day = today.day  # no future-dated rows
                for category, payee, rupees, day in _MONTHLY:
                    if day <= last_day:
                        label = "Home" if payee == "Flat Rent" else None
                        add(first.replace(day=day), category, payee, rupees, False, label)
                for category, payees, (low, high), visits, on_card in _SPENDING:
                    count = max(1, round(visits * last_day / 30 * rng.uniform(0.7, 1.3)))
                    for _ in range(count):
                        day = first.replace(day=rng.randint(1, last_day))
                        label = "Weekend trip" if index == 1 and day.day in (14, 15) else None
                        add(day, category, rng.choice(payees), rng.randint(low, high),
                            on_card and rng.random() < 0.6, label)
                if index == 1:  # one trip, labelled, to show grouping by label
                    trip = first.replace(day=14)
                    add(trip, "Transit & Travel", "Hill Station Resort", 9800, True, "Weekend trip")
                    add(trip, "Food & Dining", "Lakeview Diner", 1450, True, "Weekend trip")
            conn.executemany(
                "INSERT INTO transactions (gmail_id, source_bank, template, parser_version, "
                "txn_date, received_at, direction, amount_minor, instrument, account_last4, "
                "counterparty, category_id, label_id) "
                "VALUES (?, 'DEMO', 'demo', 0, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                rows,
            )
            for first in _months(today)[:-1]:
                conn.execute(
                    "INSERT INTO month_reviews (month, reviewed_at) VALUES (?, ?)",
                    (f"{first:%Y-%m}", f"{first:%Y-%m}-28T10:00:00Z"),
                )
        conn.execute("PRAGMA journal_mode = DELETE")  # single file, safe to rename
