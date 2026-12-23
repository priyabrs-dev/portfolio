# Finance tool runbook (`/tools/finance/`)

A private Dash tool that turns HDFC Bank alert emails into a monthly spending review.
A one-shot sync job reads Gmail (read-only OAuth), parses alerts, and writes to SQLite. The
web app reads that database. This page covers the one-time setup, deployment and
day-to-day operations.

## How it is protected

| Asset | Where it lives | Who can read it |
|---|---|---|
| Gmail token (can read your **whole** mailbox) | `secrets/gmail/token.enc`, Fernet-encrypted | only the `finance-sync` job, which mounts it read-only. The key is in `finance-sync.env` |
| `finance.db` (parsed transactions) | `data/finance/` (0700, uid 10001) | the hub and the sync job |
| Backups | `backups/finance/*.db.age` | anyone holding your **age private key**, which stays on your laptop |

- The web container never gets the token, its key, or the Google libraries; a test enforces this.
- No email bodies are stored. Each row holds only the amount, date, payee (masked), the
  last 4 digits of the account, and the category. Gmail stays the source of truth.
- Mails are processed **default-deny**. A mail is stored only if it passes every step:
  1. The sender is authenticated by Gmail (DMARC, or aligned DKIM).
  2. It is not an OTP or auth mail.
  3. A strict template matches it.
  4. Every captured field is valid.

  Everything else is logged by message id and reason only.
- `/tools/finance/` is `visibility = "private"`. Pages and callbacks require the owner
  session, cross-origin writes are rejected, and responses are sent with `no-store`.

## 1. Google Cloud (one time)

1. Go to https://console.cloud.google.com, create a project, then open **APIs & Services → Enable APIs** and enable the **Gmail API**.
2. Set up the **OAuth consent screen**:
   - User type: **External**. App name: anything.
   - Scope: only `https://www.googleapis.com/auth/gmail.readonly`.
   - Click **Publish app** so the status reads **In production**. Do *not* submit it for verification.
   - Why not stay in Testing? Google expires refresh tokens after 7 days in Testing mode, so
     the sync would break every week. An unverified app in production works for personal
     use (up to 100 users); you click through a warning once.
3. **Credentials → Create credentials → OAuth client ID → Desktop app.** Download the JSON
   and move it to `secrets/gmail/client_secret.json` (gitignored).

## 2. On your laptop

```bash
make install
cp finance-sync.env.example finance-sync.env && chmod 600 finance-sync.env
make finance-key            # paste the FINANCE_TOKEN_KEY=... line into finance-sync.env
make auth-gmail CLIENT_SECRETS=secrets/gmail/client_secret.json
```

The browser opens. Choose your account, then **Advanced → Go to … (unsafe)**, and allow
read-only access. The encrypted token is written to `secrets/gmail/token.enc`, the same path as on the server. After
that you can delete the client-secret JSON.

First sync and a check of the results:

```bash
make sync-finance SINCE=2026-08-01      # backfill; later runs are incremental
sqlite3 instance/finance/finance.db \
  "select status, reason, count(*) from ingest_log group by 1, 2"
make dev                                 # log in, open /tools/finance/
```

### Preview the dashboard before connecting Gmail

Export a few alerts from Gmail (open the mail, then **⋮ → Download message**) into
`instance/finance/samples/`, then:

```bash
make finance-preview     # imports the samples into instance/finance-preview/ and starts the app
```

Log in and open `/tools/finance/`. The preview uses its **own database**, so it can never mix
with real synced data. (Imported rows have different ids from Gmail's, so mixing the two
would double-count.) Delete `instance/finance-preview/` whenever you like. The samples folder
holds real emails: keep it out of git, chats and screenshots.

### Tuning the parser to your real alerts (do this before trusting the numbers)

The HDFC templates in `hub/services/finance/parsers/hdfc.py` follow HDFC's usual wording but
are unverified. Alerts that don't match show up as **"not recognised"** on the dashboard,
with links to open each one in Gmail.

1. Put the alerts in `instance/finance/samples/` as raw `.eml` files (or `.txt` bodies). That
   folder is gitignored, so the files never leave your machine.
2. Run `make test`. `test_local_samples` requires every sample to parse or be a known
   skip (OTP, or a non-transaction notice such as a declined-payment check).
3. Adjust or add templates, and bump `HdfcParser.version`. Add a *synthetic* copy of each
   new template to `tests/finance_helpers.py`.
4. Re-process earlier failures:
   `.venv/bin/python -m hub.finance_sync sync --retry-unparsed` (with the env from
   `finance-sync.env`; `make sync-finance` sets it up).

Also check that the sender addresses and DKIM domains in `HdfcParser.senders` / `domains`
match the `From` and `Authentication-Results` headers of a real alert. In Gmail, use
**⋮ → Show original**.

### Labels

Besides the automatic category, each transaction can carry **one free-text label** (up to 30
characters), for ad-hoc groups like "Goa trip" or "Gifts". Type it in the ledger's **Label**
column and press Enter; labels you've used before appear as suggestions. Names are
case-insensitive, and a label disappears when no transaction uses it any more.

- The toolbar's **Group charts by → Label** switches the donut and the daily chart from
  categories to labels. Transactions without a label show as "Unlabelled".
- Ticking *Apply … to every transaction from that payee* labels all existing transactions from
  that payee. It does not label future alerts.
- Totals and the KPI cards don't change with labels, only the chart groupings.

### Categories

- Category **kinds** decide how a transaction counts:
  - `expense`: counts as spending. Credits in an expense category are refunds and net off.
  - `income`: counts as income.
  - `investment`: counts as savings.
  - `transfer`: excluded from totals entirely. Credit-card bill payments are a transfer,
    because the card spends were already counted.
- To exclude transfers between your own accounts: change one such transaction's category
  to **Transfers**, and tick *Apply to every transaction from that payee*. That saves a rule,
  and future alerts from the same payee are categorized the same way.

### Tracked accounts and manual entries

`FINANCE_ACCOUNTS` in `.env` (comma-separated last 4 digits, e.g. `1234`) limits the dashboard
to those accounts; set it on the server too. Other accounts and cards stay in the database but
are hidden, and the "Credit Card Payment" category counts as spending (the card's own purchases
no longer do). A debit card draws from your account but has its own ending, so add that too.
Empty means everything is shown and card bill payments are excluded. Restart after changing it.

Salary, payments with no alert and the like go in through **Add expense or income** (the
category decides whether it is income, spending or an investment). Manual rows are always
shown and are the only rows that can be deleted. They exist only in the database you typed them
into, so copy or back up that database rather than rebuilding it from Gmail.

## 3. On the server

```bash
cd /opt/portfolio
sudo mkdir -p data/finance secrets/gmail backups/finance
sudo chown 10001:10001 data/finance secrets/gmail && sudo chmod 700 data/finance secrets/gmail
sudo chown deploy: backups/finance && chmod 700 backups/finance
sudo apt install -y age

# from the laptop:
scp secrets/gmail/token.enc deploy@HOST:/tmp/token.enc
scp finance-sync.env deploy@HOST:/opt/portfolio/finance-sync.env   # with server paths
scp -r deploy/systemd deploy/finance-backup.sh deploy@HOST:/opt/portfolio/deploy/
# the laptop DB holds manual entries, labels and categories; copy a consistent snapshot
# (not the live file, which may have unflushed WAL changes). Stop `make dev` first.
mkdir -p backups/finance && sqlite3 instance/finance/finance.db ".backup 'backups/finance/to-server.db'"
scp backups/finance/to-server.db deploy@HOST:/tmp/finance.db

# back on the server:
sudo install -o 10001 -g 10001 -m 600 /tmp/token.enc secrets/gmail/token.enc && rm /tmp/token.enc
sudo install -o 10001 -g 10001 -m 600 /tmp/finance.db data/finance/finance.db && rm /tmp/finance.db
chmod 600 finance-sync.env
grep -q FINANCE_TOKEN_KEY .env && echo "REMOVE FINANCE_TOKEN_KEY FROM .env"   # must print nothing
```

In the server's `finance-sync.env`, set `FINANCE_TOKEN_KEY` (the same key as on the
laptop). `FINANCE_DATA_DIR` and `FINANCE_TOKEN_FILE` are already set by Compose.

Backups: on your laptop, from the repo root, run
`mkdir -p secrets/age && age-keygen -pq=false -o secrets/age/finance.key` (gitignored;
`-pq=false` because the `age` in Ubuntu 24.04 is too old for the new `age1pq1…` keys). Also save its
contents in your password manager. Never copy it to the server. Put its **public** key on the server:

```bash
echo 'AGE_RECIPIENT=age1...' | sudo tee /opt/portfolio/backup.env && sudo chmod 600 /opt/portfolio/backup.env
```

Install the timers and the **Sync now** trigger, then run each once. The dashboard's
**Sync now** button only drops a `sync-requested` file in `data/finance/`;
`finance-sync.path` sees it and starts `finance-sync.service`. The web app never gets the
Gmail token.

```bash
sudo cp deploy/systemd/finance-* /etc/systemd/system/ && sudo systemctl daemon-reload
sudo systemctl enable --now finance-sync.timer finance-backup.timer finance-sync.path
sudo systemctl start finance-sync.service && journalctl -u finance-sync -n 20
sudo systemctl start finance-backup.service && ls -l backups/finance
docker compose up -d hub      # picks up the new data volume
```

Checks:

- `docker inspect portfolio-hub-1 --format '{{json .Mounts}}'` lists **no** `/secrets` mount.
- The dashboard shows a recent "Last sync".
- `docker stats` stays under the 160 MB cap while the job runs.

## 4. Operations

- **Pull backups** from the laptop now and then:
  `rsync -av deploy@HOST:/opt/portfolio/backups/finance/ backups/finance/`
- **Restore drill** (do one now):
  `age -d -i secrets/age/finance.key backups/finance/finance-….db.age > /tmp/f.db && sqlite3 /tmp/f.db "select count(*) from transactions"`.
  To restore on the server:
  1. `docker compose stop hub`.
  2. Replace `data/finance/finance.db` and delete the `-wal`/`-shm` files.
  3. `chown 10001` the new file.
  4. `docker compose start hub`.
- **"Gmail access expired or was revoked"** on the dashboard: re-run `make auth-gmail` on the
  laptop and copy the new `token.enc` as in §3. Changing your Google password can also
  revoke the token.
- **If the server or the token may have leaked**:
  1. Revoke access at https://myaccount.google.com/permissions (third-party access).
  2. Rotate `FINANCE_TOKEN_KEY`.
  3. Re-authorize.
- **Stale sync** (more than 24 h): check `systemctl list-timers finance-sync.timer` and
  `journalctl -u finance-sync`.
- **Adding another bank**: write a parser in `hub/services/finance/parsers/` that
  implements `BankParser` (with its senders, domains and templates), then add it to `PARSERS`.
