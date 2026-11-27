"""Synthetic Gmail messages for finance tests. No real alert text lives in the repo."""

from __future__ import annotations

import base64
from datetime import UTC, datetime

from hub.services.finance.models import RawMessage

GOOD_AUTH = (
    "mx.google.com; dkim=pass header.i=@hdfcbank.bank.in header.s=s1 header.b=abc; "
    "spf=pass (google.com: domain of alerts@hdfcbank.bank.in designates 1.2.3.4) "
    "smtp.mailfrom=alerts@hdfcbank.bank.in; dmarc=pass (p=REJECT sp=REJECT dis=NONE) "
    "header.from=hdfcbank.bank.in"
)
FAIL_AUTH = (
    "mx.google.com; dkim=fail header.i=@evil.example; spf=softfail smtp.mailfrom=x@evil.example; "
    "dmarc=fail (p=REJECT) header.from=hdfcbank.bank.in"
)
SENDER = "HDFC Bank InstaAlerts <alerts@hdfcbank.bank.in>"
FOOTER = (
    " If you did not authorize this transaction, please report it immediately by calling "
    "18002586161. Never share your OTP, PIN or CVV with anyone. Warm Regards, HDFC Bank"
)

UPI_DEBIT = (
    "Dear Customer, Greetings from HDFC Bank! Rs.250.00 is debited from your account ending "
    "1234 towards VPA swiggy@icici (SWIGGY) on 12-10-26. UPI transaction reference no.: "
    "428612345678." + FOOTER
)
UPI_CREDIT = (
    "Dear Customer, Greetings from HDFC Bank! We're writing to inform you that Rs.1,500.00 "
    "has been successfully credited to your HDFC Bank account ending in 1234. Transaction "
    "Details: a. Date: 13-10-26 b. Sender: RAHUL K (VPA: 9876543210@ybl) c. UPI Reference "
    "No.: 428612345679. Avl bal: Rs 45,678.90" + FOOTER
)
UPI_CARD = (
    "Dear Customer, Greetings from HDFC Bank! We're sharing this alert to help you quickly "
    "check a recent UPI transaction made using your RuPay Credit Card. Transaction Details: "
    "Rs.321.00 has been debited from your RuPay Credit Card (ending 5678) Paid to "
    "merchant@hdfcbank Date: 18-10-26 UPI Transaction Reference Number: 428612345680." + FOOTER
)
DECLINED = (
    "Dear Customer, We tried reaching you to verify and confirm a recent declined "
    "transaction. Transaction Details: Date: 21-10-2026 10:00:00.000 Amount: Rs.111 "
    "Recipient VPA: SHOP@RBLBANK. Please forward this email with your response."
)
BIOMETRIC = (
    "Dear Customer, Biometric authentication has been enabled for UPI payments on (UPI App) "
    "linked to your bank account (1234). You can now approve UPI transactions using your "
    "phone's fingerprint."
)
CARD_SPEND = (
    "Dear Card Member, Thank you for using your HDFC Bank Credit Card ending 4012 for "
    "Rs 1,23,456.78 at AMAZON PAY INDIA on 14-10-2026 10:15:30. Authorization code:- 123456."
    + FOOTER
)
CARD_REFUND = (
    "Dear Card Member, Rs.499.00 has been refunded to your HDFC Bank Credit Card ending 4012 "
    "from MYNTRA DESIGNS on 15-10-2026." + FOOTER
)
CC_BILL = (
    "Dear Customer, Rs. 20000.00 has been debited from your HDFC Bank account ending 1234 "
    "to HDFC BANK CREDIT CARD 4012 on 20-10-26." + FOOTER
)
SALARY = (
    "Dear Customer, Rs. 1,00,000.00 has been credited to account XX1234 on 01-10-26 by "
    "NEFT ACME TECHNOLOGIES PVT LTD. Avl bal Rs 2,00,000.00" + FOOTER
)
FOREIGN = (
    "Dear Card Member, Thank you for using your HDFC Bank Credit Card ending 4012 for "
    "USD 12.00 at GITHUB INC on 16-10-2026 08:01:02." + FOOTER
)
CARD_TRANSACTION = (
    "Dear Customer, Greetings from HDFC Bank. Thank you for using your HDFC Bank Credit Card "
    "ending in 4012.You made a transaction of Rs. 310.50 at PAY*SWIGGY FOOD on 17-10-2026 "
    "13:05:09. Authorization code: 123456" + FOOTER
)
EMANDATE_UPCOMING = (
    "Dear Customer, There is an upcoming E-mandate (Auto payment) of INR 99.00 for Example "
    "Play. Amount will be debited from your HDFC Bank Credit Card ending 4012 on 20/10/2026."
    + FOOTER
)
EMANDATE_PAID = (
    "Dear Customer, Greetings from HDFC Bank! Your Example Play bill, set up through E-mandate "
    "(Auto payment), has been successfully paid using your HDFC Bank Credit Card ending 4012. "
    "Transaction Details: Amount: INR 99.00 Date: 17/10/2026 Mandate ID: AbC123xyz" + FOOTER
)
CARD_SETTINGS = (
    "Dear Customer, This is to inform you have modified Card usage settings for Credit Card "
    "ending with XX4012 on 17-10-2026 via Online Banking." + FOOTER
)
OTP_MAIL = (
    "Dear Customer, 482913 is the OTP for transaction of INR 1500.00 at AMAZON on your HDFC "
    "Bank Card ending 4012. Valid for 5 mins. Do not share it with anyone."
)
OTP_LOOKALIKE = (
    "Dear Card Member, OTP 482913 for INR 500.00 spent on your HDFC Bank Card ending 4012 "
    "at AMAZON on 14-10-2026."
)
NEWSLETTER = "Dear Customer, enjoy 10% cashback on festive shopping with HDFC Bank cards!"

RECEIVED = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)


def b64(text: str) -> str:
    return base64.urlsafe_b64encode(text.encode()).decode().rstrip("=")


def message(
    text: str,
    *,
    gmail_id: str = "m1",
    subject: str = "View: Account update for your HDFC Bank A/c",
    sender: str = SENDER,
    auth: str | None = GOOD_AUTH,
    html: bool = True,
    received: datetime = RECEIVED,
) -> RawMessage:
    if html:
        body = f"<html><head><style>p{{}}</style></head><body><p>{text}</p></body></html>"
        payload = {
            "mimeType": "multipart/alternative",
            "parts": [{"mimeType": "text/html", "body": {"data": b64(body)}}],
        }
    else:
        payload = {"mimeType": "text/plain", "body": {"data": b64(text)}}
    headers = [("From", sender), ("Subject", subject)]
    if auth is not None:
        headers.insert(0, ("Authentication-Results", auth))
    return RawMessage(
        gmail_id=gmail_id,
        internal_date_ms=int(received.timestamp() * 1000),
        headers=tuple(headers),
        payload=payload,
    )


from hub.services.finance.eml import load_eml  # noqa: E402,F401  (re-exported for tests)
