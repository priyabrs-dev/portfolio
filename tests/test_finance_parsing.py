from datetime import date
from pathlib import Path

import pytest

from hub.services.finance import categorizer
from hub.services.finance.guards import looks_like_otp, sender_authenticated
from hub.services.finance.mime import extract_text
from hub.services.finance.money import format_inr, parse_date, shift_month, to_minor
from hub.services.finance.pipeline import process
from hub.services.finance.sanitizer import clean_counterparty, sanitize

from . import finance_helpers as fx

RULES = categorizer.sort_rules(categorizer.seed_rules())


def run(text, **kwargs):
    return process(fx.message(text, **kwargs), RULES)


# ---------------------------------------------------------------- money / dates


@pytest.mark.parametrize(
    ("raw", "minor"),
    [("250.00", 25000), ("1,23,456.78", 12345678), ("500", 50000), ("0.5", 50)],
)
def test_to_minor(raw, minor):
    assert to_minor(raw) == minor


@pytest.mark.parametrize("raw", ["0", "0.00", "abc", "1.234", "99999999999"])
def test_to_minor_rejects(raw):
    assert to_minor(raw) is None


@pytest.mark.parametrize(
    "raw", ["12-10-26", "12-10-2026", "12/10/2026", "12 Oct 2026", "12 Oct, 2026", "2026-10-12"]
)
def test_parse_date_formats(raw):
    assert parse_date(raw) == date(2026, 10, 12)


def test_format_inr_indian_grouping():
    assert format_inr(12345678) == "₹1,23,457"
    assert format_inr(12345678, decimals=True) == "₹1,23,456.78"
    assert format_inr(-50000) == "-₹500"
    assert format_inr(99_00) == "₹99"


def test_shift_month_wraps_years():
    assert shift_month("2026-01", -1) == "2025-12"
    assert shift_month("2025-12", 1) == "2026-01"


# ---------------------------------------------------------------- mime / sanitizer


def test_extract_text_from_html_drops_style_and_collapses_space():
    text = extract_text(fx.message("Hello&nbsp;  <b>world</b>").payload)
    assert text == "Hello world"


def test_extract_text_prefers_plain():
    payload = {
        "mimeType": "multipart/alternative",
        "parts": [
            {"mimeType": "text/plain", "body": {"data": fx.b64("plain body")}},
            {"mimeType": "text/html", "body": {"data": fx.b64("<p>html body</p>")}},
        ],
    }
    assert extract_text(payload) == "plain body"


def test_sanitize_masks_numbers_vpas_and_balances():
    text = sanitize(
        "Card 4111 1111 1111 1234 acct 50100123456789 to 9876543210@ybl on 12-10-26. "
        "Avl bal: Rs 45,678.90 Amount Rs.123456789.00"
    )
    assert "4111" not in text and "XX1234" in text
    assert "XX6789" in text and "50100123456789" not in text
    assert "******3210@ybl" in text
    assert "45,678" not in text
    assert "12-10-26" in text  # dates survive
    assert "123456789.00" in text  # decimals survive


def test_clean_counterparty_truncates():
    assert len(clean_counterparty("X" * 200)) == 64


# ---------------------------------------------------------------- guards


def test_sender_authenticated_dmarc_pass():
    assert sender_authenticated([fx.GOOD_AUTH], fx.SENDER, ("hdfcbank.bank.in",))


def test_sender_rejected_on_fail_or_missing_or_wrong_domain():
    allowed = ("hdfcbank.bank.in",)
    assert not sender_authenticated([fx.FAIL_AUTH], fx.SENDER, allowed)
    assert not sender_authenticated([], fx.SENDER, allowed)
    assert not sender_authenticated([fx.GOOD_AUTH], "x@evil.example", allowed)


def test_only_topmost_gmail_auth_header_is_trusted():
    # An attacker-supplied "pass" header below Gmail's real "fail" must not count.
    allowed = ("hdfcbank.bank.in",)
    assert not sender_authenticated([fx.FAIL_AUTH, fx.GOOD_AUTH], fx.SENDER, allowed)


def test_otp_detection():
    assert looks_like_otp("", fx.OTP_MAIL)
    assert looks_like_otp("", fx.OTP_LOOKALIKE)
    assert looks_like_otp("Your One Time Password", "anything")
    # "Never share your OTP" footers and authorization codes are not OTP mails.
    assert not looks_like_otp("Account update", fx.UPI_DEBIT)
    assert not looks_like_otp("Account update", fx.CARD_SPEND)


# ---------------------------------------------------------------- pipeline


def test_upi_debit():
    out = run(fx.UPI_DEBIT)
    assert out.status == "parsed", out.reason
    t = out.txn
    assert (t.template, t.direction, t.amount_minor, t.account_last4) == (
        "hdfc.upi_debit", "debit", 25000, "1234",
    )
    assert t.txn_date == "2026-10-12"
    assert "SWIGGY" in t.counterparty
    assert out.category == "Food & Dining"


def test_upi_credit_uses_sender_name_and_ignores_balance():
    out = run(fx.UPI_CREDIT)
    assert out.status == "parsed", out.reason
    assert (out.txn.template, out.txn.amount_minor, out.txn.account_last4) == (
        "hdfc.upi_credit", 150000, "1234",
    )
    assert out.txn.counterparty == "RAHUL K"
    assert "9876543210" not in repr(out)
    assert out.category == "Income"


def test_upi_card_debit_has_card_instrument_and_masked_vpa_payee():
    out = run(fx.UPI_CARD)
    assert out.status == "parsed", out.reason
    t = out.txn
    assert (t.template, t.instrument, t.account_last4, t.amount_minor) == (
        "hdfc.upi_card_debit", "card", "5678", 32100,
    )
    assert t.counterparty == "merchant@hdfcbank"


def test_upi_card_debit_accepts_long_vpa_mask():
    text = fx.UPI_CARD.replace("Paid to merchant@hdfcbank", "Paid to " + "*" * 31 + "shop@indus")
    out = run(text)
    assert out.status == "parsed", out.reason
    assert (out.txn.template, out.txn.amount_minor) == ("hdfc.upi_card_debit", 32100)


def test_known_non_transactions_are_skipped_not_flagged():
    for text in (fx.DECLINED, fx.BIOMETRIC):
        out = run(text)
        assert (out.status, out.reason) == ("skipped_info", "not a transaction")


def test_card_spend_with_time_and_indian_grouping():
    out = run(fx.CARD_SPEND)
    assert out.status == "parsed", out.reason
    t = out.txn
    assert (t.instrument, t.account_last4, t.amount_minor) == ("card", "4012", 12345678)
    assert t.txn_time == "10:15:30"
    assert out.category == "Shopping"


def test_card_refund_is_credit_in_refunds():
    out = run(fx.CARD_REFUND)
    assert out.status == "parsed", out.reason
    assert out.txn.direction == "credit"
    assert out.category == "Shopping"  # matched rule MYNTRA; nets against shopping


def test_cc_bill_payment_is_transfer():
    out = run(fx.CC_BILL)
    assert out.status == "parsed", out.reason
    assert out.category == "Credit Card Payment"
    assert "4012" in out.txn.counterparty


def test_salary_credit():
    out = run(fx.SALARY, html=False)
    assert out.status == "parsed", out.reason
    assert out.txn.amount_minor == 10000000
    assert out.txn.counterparty == "NEFT ACME TECHNOLOGIES PVT LTD"
    assert out.category == "Income"


def test_foreign_currency_kept():
    out = run(fx.FOREIGN)
    assert out.status == "parsed", out.reason
    assert (out.txn.currency, out.txn.amount_minor) == ("USD", 1200)


def test_otp_mail_dropped_before_parsing():
    assert run(fx.OTP_MAIL).status == "skipped_otp"
    assert run(fx.OTP_LOOKALIKE).status == "skipped_otp"
    assert run(fx.UPI_DEBIT, subject="OTP for your transaction").status == "skipped_otp"


def test_unauthenticated_sender_rejected():
    assert run(fx.UPI_DEBIT, auth=fx.FAIL_AUTH).status == "skipped_unauth"
    assert run(fx.UPI_DEBIT, auth=None).status == "skipped_unauth"


def test_unknown_sender_and_unmatched_text():
    assert run(fx.UPI_DEBIT, sender="someone@example.com").reason == "no parser for sender"
    out = run(fx.NEWSLETTER)
    assert (out.status, out.reason) == ("unparsed", "no template matched")


def test_future_date_rejected():
    out = run(fx.UPI_DEBIT.replace("12-10-26", "12-12-26"))
    assert out.status == "unparsed"


def test_outcome_never_carries_text():
    for text in (fx.UPI_CREDIT, fx.OTP_MAIL, fx.NEWSLETTER):
        out = run(text)
        blob = repr(out)
        assert "Avl" not in blob and "482913" not in blob and "cashback" not in blob


def test_error_keeps_only_exception_type():
    bad = fx.message(fx.UPI_DEBIT)
    broken = type(bad)(bad.gmail_id, bad.internal_date_ms, bad.headers, {"parts": "nope"})
    out = process(broken, RULES)
    assert out.status == "error" and out.reason in {"AttributeError", "TypeError"}


# ---------------------------------------------------------------- categorizer


def _cat(name, direction="debit", template="hdfc.upi_debit", rules=RULES):
    txn = run(fx.UPI_DEBIT).txn
    txn = type(txn)(**{**txn.__dict__, "counterparty": name, "direction": direction,
                       "template": template})
    return categorizer.categorize(txn, rules)


def test_word_boundaries():
    assert _cat("OLA CABS") == "Transit & Travel"
    assert _cat("MOTOROLA STORE") == "Miscellaneous"
    assert _cat("COCA COLA") == "Miscellaneous"
    assert _cat("CREDITACCESS GRAMEEN") == "Miscellaneous"  # CRED must not match CREDIT...


def test_longest_pattern_wins():
    assert _cat("AMAZON PRIME") == "Subscriptions & Media"
    assert _cat("SWIGGY INSTAMART") == "Groceries"
    assert _cat("JIO HOTSTAR") == "Subscriptions & Media"
    assert _cat("UPI/TATA 1MG") == "Healthcare"


def test_defaults_by_direction():
    assert _cat("RANDOM PERSON", direction="credit") == "Income"
    assert _cat("RANDOM SHOP", direction="credit", template="hdfc.card_refund") == "Refunds"


def test_user_rule_beats_seed():
    user = categorizer.Rule("SWIGGY", "word", "Transfers", categorizer.USER_PRIORITY, "user")
    rules = categorizer.sort_rules([*categorizer.seed_rules(), user])
    assert _cat("SWIGGY", rules=rules) == "Transfers"


def test_card_transaction_wording():
    out = run(fx.CARD_TRANSACTION)
    assert out.status == "parsed", out.reason
    t = out.txn
    assert (t.template, t.amount_minor, t.account_last4) == ("hdfc.card_transaction", 31050, "4012")
    assert t.txn_time == "13:05:09"


def test_emandate_paid():
    out = run(fx.EMANDATE_PAID)
    assert out.status == "parsed", out.reason
    t = out.txn
    assert (t.template, t.amount_minor, t.account_last4, t.txn_date) == (
        "hdfc.emandate_paid", 9900, "4012", "2026-10-17",
    )
    assert t.counterparty.upper().startswith("EXAMPLE PLAY")


@pytest.mark.parametrize("text", [fx.EMANDATE_UPCOMING, fx.CARD_SETTINGS])
def test_future_and_settings_notices_are_not_transactions(text):
    assert run(text).status == "skipped_info"


def test_mail_with_several_alerts_yields_each_transaction():
    out = run(fx.UPI_DEBIT + " " + fx.CARD_TRANSACTION)
    assert out.status == "parsed", out.reason
    assert out.txn.amount_minor == 25000
    assert [t.amount_minor for t, _ in out.extra] == [31050]


def test_one_bad_alert_makes_the_whole_mail_unparsed():
    bad = fx.UPI_DEBIT.replace("on 12-10-26", "on 99-99-99")
    assert run(bad + " " + fx.CARD_TRANSACTION).status == "unparsed"


# ---------------------------------------------------------------- local real samples

SAMPLES = Path(__file__).resolve().parent.parent / "instance" / "finance" / "samples"


@pytest.mark.skipif(not SAMPLES.is_dir(), reason="no local samples (gitignored, owner-only)")
def test_local_samples():
    """Real alerts saved in instance/finance/samples/ (never committed): raw `.eml` files
    exported from Gmail ("Download message"), or redacted `.txt` bodies. Every sample must
    parse or be a known skip; anything unparsed means a template needs work."""
    samples = sorted([*SAMPLES.glob("*.eml"), *SAMPLES.glob("*.txt")])
    allowed = {"parsed", "skipped_otp", "skipped_info"}
    bad = []
    for sample in samples:
        if sample.suffix == ".eml":
            out = process(fx.load_eml(sample), RULES)
        else:
            out = run(sample.read_text(), html=False)
        if out.status not in allowed:
            bad.append(f"{sample.name}: {out.status} ({out.reason})")
    assert not bad, "\n".join(bad)
