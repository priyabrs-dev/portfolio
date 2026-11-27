import os
import sqlite3
import stat
from datetime import date

import pytest

from hub.services.finance import db, queries
from hub.services.finance.pipeline import process

from . import finance_helpers as fx


@pytest.fixture
def db_path(tmp_path):
    path = tmp_path / "finance" / "finance.db"
    with db.connect(path, create=True) as conn:
        db.migrate(conn)
    return path


@pytest.fixture
def conn(db_path):
    with db.connect(db_path) as c:
        yield c


def ingest(conn, text, gmail_id, **kwargs):
    rules = db.load_rules(conn)
    out = process(fx.message(text, gmail_id=gmail_id, **kwargs), rules)
    db.record_outcome(conn, out, db.category_ids(conn))
    return out


@pytest.fixture
def seeded(conn):
    ingest(conn, fx.UPI_DEBIT, "a")  # 250 food
    ingest(conn, fx.UPI_CREDIT, "b")  # 1,500 income (friend)
    ingest(conn, fx.CARD_SPEND, "c")  # 1,23,456.78 shopping
    ingest(conn, fx.CARD_REFUND, "d")  # -499 shopping (refund)
    ingest(conn, fx.CC_BILL, "e")  # 20,000 transfer: excluded
    ingest(conn, fx.SALARY, "f")  # 1,00,000 income
    ingest(conn, fx.FOREIGN, "g")  # USD: excluded from totals
    ingest(conn, fx.OTP_MAIL, "h")  # skipped
    ingest(conn, fx.NEWSLETTER, "i")  # unparsed
    return conn


def test_migrate_is_idempotent_and_enables_wal(db_path):
    with db.connect(db_path) as conn:
        assert db.migrate(conn) == db.SCHEMA_VERSION
        assert db.migrate(conn) == db.SCHEMA_VERSION
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("SELECT COUNT(*) FROM categories").fetchone()[0] > 5
        seeds = conn.execute("SELECT COUNT(*) FROM merchant_rules").fetchone()[0]
        db.refresh_seeds(conn)
        assert conn.execute("SELECT COUNT(*) FROM merchant_rules").fetchone()[0] == seeds


def test_data_dir_and_file_are_owner_only(db_path):
    assert stat.S_IMODE(os.stat(db_path.parent).st_mode) == 0o700
    assert stat.S_IMODE(os.stat(db_path).st_mode) & 0o077 == 0


def test_connect_without_create_requires_file(tmp_path):
    with pytest.raises(db.DatabaseMissing), db.connect(tmp_path / "nope.db"):
        pass


def test_duplicate_gmail_id_is_ignored(conn):
    ingest(conn, fx.UPI_DEBIT, "dup")
    ingest(conn, fx.UPI_DEBIT, "dup")
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 1
    assert db.seen_ids(conn, ["dup", "new"], retry_unparsed=False) == {"dup"}


def test_add_category(conn):
    assert db.add_category(conn, "  Pets  ", "expense") is None
    assert "Pets" in db.category_ids(conn)
    assert "exists" in db.add_category(conn, "pets", "expense")  # case-insensitive
    assert "exists" in db.add_category(conn, "Income", "income")  # clashes with a seed
    assert db.add_category(conn, "", "expense") and db.add_category(conn, "X" * 33, "expense")
    assert db.add_category(conn, "Odd", "bogus")
    db.migrate(conn)  # re-seeding keeps the custom category
    assert "Pets" in db.category_ids(conn)


def test_every_alert_in_one_mail_is_stored_once(conn):
    text = fx.UPI_DEBIT + " " + fx.CARD_TRANSACTION
    ingest(conn, text, "multi")
    ingest(conn, text, "multi")  # re-sync must not duplicate
    rows = conn.execute("SELECT gmail_id, amount_minor FROM transactions ORDER BY id").fetchall()
    assert [(r[0], r[1]) for r in rows] == [("multi", 25000), ("multi#1", 31050)]
    assert conn.execute("SELECT COUNT(*) FROM ingest_log").fetchone()[0] == 1


def test_seen_ids_can_retry_unparsed(conn):
    ingest(conn, fx.NEWSLETTER, "u")
    assert db.seen_ids(conn, ["u"], retry_unparsed=False) == {"u"}
    assert db.seen_ids(conn, ["u"], retry_unparsed=True) == set()


def test_no_email_text_persisted(seeded, db_path):
    dump = "\n".join(seeded.iterdump())
    for needle in ("Avl", "45,678", "9876543210", "482913", "cashback", "OTP"):
        assert needle not in dump


def test_month_summary_excludes_transfers_and_nets_refunds(seeded):
    s = queries.month_summary(seeded, "2026-10")
    assert s.spend_minor == 25000 + 12345678 - 49900
    assert s.income_minor == 150000 + 10000000
    assert s.foreign_count == 1
    assert s.net_minor == s.income_minor - s.spend_minor
    assert s.savings_rate == pytest.approx(s.net_minor / s.income_minor)


def test_by_category_and_daily(seeded):
    cats = dict(queries.by_category(seeded, "2026-10"))
    assert cats == {"Shopping": 12345678 - 49900, "Food & Dining": 25000}
    days = dict(queries.daily(seeded, "2026-10"))
    assert days["2026-10-12"] == 25000 and "2026-10-20" not in days  # CC bill excluded


def test_month_over_month_oldest_first(seeded):
    months = [m.month for m in queries.month_over_month(seeded, "2026-10")]
    assert months == ["2026-07", "2026-08", "2026-09", "2026-10"]


def test_ledger_paging(seeded):
    rows, total = queries.ledger(seeded, "2026-10", page=0, page_size=3)
    assert total == 7 and len(rows) == 3
    assert rows[0]["txn_date"] >= rows[-1]["txn_date"]
    rows2, _ = queries.ledger(seeded, "2026-10", page=2, page_size=3)
    assert len(rows2) == 1


def test_unparsed_lists_failures_but_not_otps(seeded):
    ids = {r["gmail_id"] for r in queries.unparsed(seeded, "2026-10")}
    assert ids == {"i"}


def test_override_precedence_and_clear(seeded):
    ids = db.category_ids(seeded)
    txn_id = seeded.execute("SELECT id FROM transactions WHERE gmail_id = 'a'").fetchone()[0]
    assert db.set_override(seeded, txn_id, ids["Transfers"])
    assert queries.month_summary(seeded, "2026-10").spend_minor == 12345678 - 49900
    assert not db.set_override(seeded, txn_id, ids["Transfers"])  # no-op
    assert db.set_override(seeded, txn_id, ids["Food & Dining"])  # back to auto clears
    row = seeded.execute("SELECT override_category_id FROM transactions WHERE id = ?", (txn_id,))
    assert row.fetchone()[0] is None


def test_apply_to_merchant_creates_user_rule(seeded):
    ids = db.category_ids(seeded)
    txn_id = seeded.execute("SELECT id FROM transactions WHERE gmail_id = 'b'").fetchone()[0]
    assert db.apply_to_merchant(seeded, txn_id, ids["Transfers"]) == 1
    rules = db.load_rules(seeded)
    assert rules[0].source == "user" and rules[0].category == "Transfers"
    # A future alert from the same counterparty now lands in Transfers.
    out = ingest(seeded, fx.UPI_CREDIT, "b2")
    assert out.category == "Transfers"


def test_month_review_toggle(seeded):
    assert queries.is_month_reviewed(seeded, "2026-10") is None
    db.mark_month_reviewed(seeded, "2026-10")
    assert queries.is_month_reviewed(seeded, "2026-10")
    db.mark_month_reviewed(seeded, "2026-10", reviewed=False)
    assert queries.is_month_reviewed(seeded, "2026-10") is None


def test_sync_run_bookkeeping(conn):
    run_id = db.start_run(conn, "2026-10-01T00:00:00Z")
    assert db.last_successful_start(conn) is None
    db.finish_run(conn, run_id, "ok", fetched=3, parsed=2, skipped=1)
    assert db.last_successful_start(conn) is not None
    assert queries.last_run(conn)["parsed"] == 2


def test_backup_is_consistent_copy(seeded, tmp_path):
    out = tmp_path / "backup.db"
    db.backup(seeded, out)
    copy = sqlite3.connect(out)
    try:
        assert copy.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 7
        assert copy.execute("PRAGMA journal_mode").fetchone()[0] == "delete"
    finally:
        copy.close()
    assert stat.S_IMODE(os.stat(out).st_mode) & 0o077 == 0


def test_check_constraints_reject_bad_rows(conn):
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO transactions (gmail_id, source_bank, template, parser_version, "
            "txn_date, received_at, direction, amount_minor, instrument, account_last4, "
            "counterparty, category_id) VALUES ('x','HDFC','t',1,'2026-10-01','z','debit',"
            "100,'card','12345678','A',1)"
        )


# ---------------------------------------------------------------- labels


def _txn_id(conn, gmail_id):
    return conn.execute("SELECT id FROM transactions WHERE gmail_id = ?", (gmail_id,)).fetchone()[0]


def test_set_label_is_case_insensitive_trimmed_and_idempotent(seeded):
    txn = _txn_id(seeded, "a")
    assert db.set_label(seeded, txn, "  Goa   Trip ")
    assert queries.labels(seeded) == ["Goa Trip"]
    assert not db.set_label(seeded, txn, "goa trip")  # same label, different case: no-op
    other = _txn_id(seeded, "c")
    assert db.set_label(seeded, other, "GOA TRIP")  # reuses the existing label row
    assert queries.labels(seeded) == ["Goa Trip"]
    assert seeded.execute("SELECT COUNT(*) FROM labels").fetchone()[0] == 1


def test_clearing_label_prunes_unused_labels(seeded):
    txn = _txn_id(seeded, "a")
    db.set_label(seeded, txn, "Temp")
    assert db.set_label(seeded, txn, "")
    assert queries.labels(seeded) == []
    assert not db.set_label(seeded, txn, None)


def test_label_length_capped_and_unknown_txn(seeded):
    txn = _txn_id(seeded, "a")
    db.set_label(seeded, txn, "x" * 100)
    assert queries.labels(seeded) == ["x" * 30]
    assert not db.set_label(seeded, 99999, "Nope")


def test_label_for_payee_updates_every_matching_row(seeded):
    ingest(seeded, fx.UPI_DEBIT.replace("12-10-26", "13-10-26"), "a2")  # same payee again
    txn = _txn_id(seeded, "a")
    assert db.set_label_for_payee(seeded, txn, "Food delivery") == 2
    assert db.set_label_for_payee(seeded, txn, "Food delivery") == 0  # already applied
    labelled = seeded.execute("SELECT COUNT(*) FROM transactions WHERE label_id IS NOT NULL")
    assert labelled.fetchone()[0] == 2


def test_by_group_label_nets_refunds_and_buckets_unlabelled(seeded):
    db.set_label(seeded, _txn_id(seeded, "c"), "Gadgets")  # card spend 1,23,456.78
    db.set_label(seeded, _txn_id(seeded, "d"), "Gadgets")  # refund -499 joins the same label
    groups = dict(queries.by_group(seeded, "2026-10", "label"))
    assert groups == {"Gadgets": 12345678 - 49900, queries.UNLABELLED: 25000}
    # category grouping is unaffected by labels
    assert dict(queries.by_group(seeded, "2026-10", "category")) == dict(
        queries.by_category(seeded, "2026-10")
    )


def test_daily_grouped_matches_daily_totals(seeded):
    db.set_label(seeded, _txn_id(seeded, "a"), "Treat")
    for by in ("category", "label"):
        per_day: dict[str, int] = {}
        for day, _grp, total in queries.daily_grouped(seeded, "2026-10", by):
            per_day[day] = per_day.get(day, 0) + total
        assert sorted(per_day.items()) == queries.daily(seeded, "2026-10")


def test_by_group_rejects_unknown_grouping(seeded):
    with pytest.raises(KeyError):
        queries.by_group(seeded, "2026-10", "1; DROP TABLE transactions")


def test_ledger_rows_carry_label(seeded):
    db.set_label(seeded, _txn_id(seeded, "a"), "Treat")
    rows, _ = queries.ledger(seeded, "2026-10")
    assert {r["label"] for r in rows if r["gmail_id"] == "a"} == {"Treat"}


# ---------------------------------------------------------------- migration v1 -> v2


def test_v1_database_upgrades_in_place_keeping_data(tmp_path):
    path = tmp_path / "old.db"
    with db.connect(path, create=True) as conn:
        for statement in db._V1:
            conn.execute(statement)
        conn.execute("PRAGMA user_version = 1")
        db.refresh_seeds(conn)
        ids = db.category_ids(conn)
        out = process(fx.message(fx.UPI_DEBIT, gmail_id="old"), db.load_rules(conn))
        db.record_outcome(conn, out, ids)
        conn.execute(
            "INSERT INTO ingest_log (gmail_id, status, received_at, seen_at) "
            "VALUES ('u', 'unparsed', 'z', 'z')"
        )
        assert db.schema_version(conn) == 1
        assert db.migrate(conn) == db.SCHEMA_VERSION == 2
        assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 1
        assert conn.execute("SELECT status FROM ingest_log WHERE gmail_id = 'u'").fetchone()[0] \
            == "unparsed"
        # new capabilities exist
        conn.execute("INSERT INTO ingest_log (gmail_id, status, received_at, seen_at) "
                     "VALUES ('i', 'skipped_info', 'z', 'z')")
        assert db.set_label(conn, _txn_id(conn, "old"), "Migrated")
        assert db.migrate(conn) == 2  # idempotent


def test_charts_can_include_investments_without_changing_spend(seeded):
    txn_id = _txn_id(seeded, "a")
    db.set_override(seeded, txn_id, db.category_ids(seeded)["Investments"])
    assert "Investments" not in dict(queries.by_group(seeded, "2026-10"))
    assert dict(queries.by_group(seeded, "2026-10", invested=True))["Investments"] == 25000
    rows = queries.daily_grouped(seeded, "2026-10", invested=True)
    assert "Investments" in {grp for _day, grp, _total in rows}
    assert "Investments" not in dict(queries.by_category(seeded, "2026-10"))


def test_tracking_one_account_hides_cards_and_counts_card_bill(seeded):
    # Synthetic fixtures: account 1234; card 4012. CC_BILL (20,000) is paid from 1234.
    only = ("1234",)
    rows, total = queries.ledger(seeded, "2026-10", accounts=only)
    assert total and {r["account_last4"] for r in rows} == {"1234"}
    cats = dict(queries.by_category(seeded, "2026-10", only))
    assert cats["Credit Card Payment"] == 2000000
    assert "Shopping" not in cats
    assert queries.month_summary(seeded, "2026-10", only).spend_minor == sum(cats.values())
    assert "Credit Card Payment" not in dict(queries.by_category(seeded, "2026-10"))


def test_parse_accounts():
    assert queries.parse_accounts(" 1234, 5678 ") == ("1234", "5678")
    assert queries.parse_accounts("") == ()
    for bad in ("123", "12345", "1234' OR 1=1"):
        with pytest.raises(ValueError, match="4-digit"):
            queries.parse_accounts(bad)


def _manual(conn, **overrides):
    fields = {
        "date_text": "2026-10-05", "amount_text": "1,000.50", "description": "Salary",
        "category_id": db.category_ids(conn)["Income"], "today": date(2026, 10, 20),
    }
    return db.add_manual(conn, **{**fields, **overrides})


def test_manual_entries_count_even_when_accounts_are_filtered(conn):
    assert _manual(conn) is None
    summary = queries.month_summary(conn, "2026-10", ("1234",))
    assert summary.income_minor == 100050
    txn_id = conn.execute("SELECT id FROM transactions").fetchone()[0]
    # Recategorizing a manual income as an expense flips its sign, not a negative expense.
    db.set_override(conn, txn_id, db.category_ids(conn)["Shopping"])
    summary = queries.month_summary(conn, "2026-10")
    assert (summary.spend_minor, summary.income_minor) == (100050, 0)
    assert db.delete_manual(conn, txn_id)
    assert queries.months_available(conn) == []


def test_manual_entry_validation(conn):
    for bad in (
        {"date_text": "05-10-2026"}, {"date_text": "2026-10-21"}, {"amount_text": "-5"},
        {"amount_text": "NaN"}, {"amount_text": "Infinity"}, {"amount_text": "0"},
        {"description": "  "}, {"category_id": None},
    ):
        assert _manual(conn, **bad), bad
    assert conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0


def test_alert_transactions_cannot_be_deleted(seeded):
    assert not db.delete_manual(seeded, _txn_id(seeded, "a"))


def test_ledger_column_filters(seeded):
    def ids(**fields):
        rows, total = queries.ledger(seeded, "2026-10", filters=queries.LedgerFilter(**fields))
        assert total == len(rows)
        return {r["gmail_id"] for r in rows}

    everything = ids()
    assert ids(payee="swig") == {"a"}
    assert ids(payee="%") == set()  # literal text, not a wildcard
    assert ids(day="12") == ids(day="12-12") and "a" in ids(day="12")
    assert ids(min_amount="250", max_amount="250.00") == {"a"}
    assert ids(category_id=db.category_ids(seeded)["Food & Dining"]) == {"a"}
    assert ids(account="4012") < everything
    db.set_label(seeded, _txn_id(seeded, "a"), "Treat")
    assert ids(label="Treat") == {"a"}
    assert ids(label=queries.NO_LABEL) == everything - {"a"}
    # Unreadable input shows nothing rather than silently showing everything.
    assert ids(day="abc") == set() and ids(min_amount="x") == set()
    assert ids(account=queries.MANUAL_ACCOUNT) == set()
