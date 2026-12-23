# Infrastructure decisions

Record of the hosting choices made for the portfolio hub. Setup steps live in
[deploy.md](deploy.md) and [finance.md](finance.md); this file explains *why* the
server is built the way it is. Update it when a decision changes.

## Accounts

| Item | Value |
|---|---|
| Git repo | `priyabrs-dev/portfolio` (public) |
| Collaborator with write access | `priyabrs` (your SSH key is on this account) |
| Container images | `ghcr.io/priyabrs-dev/portfolio` (published by CI) |
| Old image path | `ghcr.io/priyabrs/portfolio`, to be deleted once the new one exists |

## Domain

| Item | Value |
|---|---|
| Domain | `priyabratasamal.com` |
| Registrar and DNS | Cloudflare |
| Records | `A` and `AAAA` for `@` and `www`, pointing at the droplet |
| Cloudflare proxy | Off ("DNS only", grey cloud) so Caddy gets its own Let's Encrypt certificate. Revisit later if wanted. |

## Droplet (DigitalOcean)

| Setting | Choice | Reason |
|---|---|---|
| Region | Bangalore (`BLR1`) | Closest to the owner and likely visitors |
| Image | Ubuntu 24.04 LTS x64 | `x64` matches CI's `linux/amd64` build. LTS is supported until 2029. |
| Image source | Plain OS, not Marketplace "Solutions" | Install Docker from Docker's official repo, so the version is known and current |
| Plan | Basic, Regular SSD, 1 vCPU / 1 GB RAM / 25 GB, about $6/month | The app is sized for 1 GB: hub capped at 450 MB, Caddy at 96 MB. $4 (512 MB) is too small. |
| Extra volume | Off | 25 GB disk is enough for the app, Docker and SQLite |
| DO backups | Off for now | Database protection comes from encrypted backups pulled to the laptop. Revisit if an off-server copy is not kept. |
| Monitoring | On | Free; CPU, RAM and disk graphs |
| IPv4 / IPv6 | Both on | IPv4 is needed for the domain and TLS; IPv6 is free. Firewall must allow 80/443 on both. |
| Startup scripts | Off | Setup is done over SSH step by step, so it can be checked and repeated |
| Managed database | Off | Costs $15/month and the app uses SQLite. Not needed for one user. |
| Authentication | SSH key only (`ed25519`, laptop key) | Password login disabled |
| Hostname | `portfolio-vps` | |

## Architecture decisions

Kept in a private decision log, `docs/context/decisions.md` (gitignored).

## Keys and secrets

| Key | Where it lives | Notes |
|---|---|---|
| Laptop SSH key (`~/.ssh/id_ed25519`) | Laptop only | Added to DigitalOcean and GitHub (`priyabrs`). Never copy the private half. |
| Other computers | Each gets its own key | Added to a GitHub account; one key per machine |
| Age private key (`secrets/age/finance.key`) | Laptop and a password manager | Without it backups cannot be read |
| Age public key | Server, `/opt/portfolio/backup.env` | Safe on the server |
| GHCR read token (PAT, `read:packages`) | Server, used once in `docker login` | Create on `priyabrs-dev` |
| Deploy key (future) | Server `authorized_keys`; private half in repo secret `DEPLOY_SSH_KEY` | Separate key used only by GitHub Actions |
| `SECRET_KEY`, `ADMIN_PASSWORD_HASH` | Server `.env` | Must be set before the app starts outside debug |
| Gmail token (`token.enc`), `FINANCE_TOKEN_KEY` | Server `secrets/gmail/` and `finance-sync.env` | Copy from the laptop; never commit |

## Private files on the laptop

Everything private lives inside the repo folder and is gitignored, so **`git clone` does not bring it
back**. Any new private file goes in one of these places and gets a row here.

| Path | What it is | If lost |
|---|---|---|
| `.env` | Local dev settings | Recreate from `.env.example` |
| `finance-sync.env` | `FINANCE_TOKEN_KEY` and local sync settings | Copy the key from the server |
| `secrets/age/finance.key` | Private key that opens the backups | **Cannot be recreated**; also in the password manager |
| `secrets/gmail/client_secret.json` | Google OAuth client | Create a new client secret in Google Cloud |
| `secrets/gmail/token.enc` | Encrypted Gmail token | Copy from the server, or `make auth-gmail` |
| `backups/finance/` | Database backups pulled from the server | `rsync` again |
| `instance/` | Local databases and sample emails | The server has the main database; samples are lost |
| `docs/context/` | Private notes, the decision log and the architecture PDF | Notes and decisions are lost |

The laptop SSH key stays in `~/.ssh`; a new laptop gets its own key.

**Before changing laptops**, and after adding a private file, make one locked bundle from the repo root.
It asks for a passphrase; keep that in the password manager and the bundle off this laptop (USB or cloud):

```bash
tar -czf - .env finance-sync.env secrets backups instance docs/context | age -p > ~/portfolio-private.tar.gz.age
```

**On the new laptop:**

1. Clone the repo, `brew install age`, and copy the bundle over.
2. From the repo root: `age -d ~/portfolio-private.tar.gz.age | tar -xzf -`
3. `make install && make tailwind && make css`
4. Create an SSH key and add it to GitHub and the server.

## Setup progress

Plain-language log of what has been done. The droplet's IP is kept out of this public
repo; find it in the DigitalOcean dashboard.

- [x] Droplet created (Ubuntu 24.04, $6 plan, Bangalore, SSH key login)
- [x] Logged in as a non-root `deploy` user
- [x] SSH locked down: no password login, no root login (verified)
- [x] Automatic security updates installed
- [x] Firewall on: SSH, 80 and 443 only (verified)
- [x] 1 GB swap added (verified)
- [x] Docker installed and `hello-world` run (verified)
- [x] Domain `priyabratasamal.com` bought on Cloudflare
- [x] DNS records `A` and `AAAA` for `@` set, Cloudflare proxy off (verified with `dig`)
- [ ] DNS `www` `AAAA` record (optional, not yet checked)
- [x] `/opt/portfolio` created, with `docker-compose.yml`, `Caddyfile` and a server `.env`
- [x] Finance database, Gmail token, `finance-sync.env` and timer files copied and owned by the app user (verified)
- [x] Image republished under `priyabrs-dev` and package made public
- [x] `docker compose up -d` run, certificate obtained, `/healthz` returns ok (hub healthy, only Caddy publishes ports)
- [x] Logged in as owner; `/tools/finance/` shows data
- [x] Finance sync timer and Sync now path unit installed (`systemctl enable --now`)
- [x] Finance backup timer installed (nightly, about 02:30 UTC)
- [x] Age backup key created on the laptop, public key added to `backup.env`, restore drill run
- [ ] Repo secrets and variable: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS`, `DEPLOY_ENABLED=true`
- [x] Google OAuth app published, so the Gmail token no longer expires after 7 days
- [ ] Delete the old `ghcr.io/priyabrs/portfolio` package
- [x] GitHub link set in `hub/content.py`
- [ ] Replace the LinkedIn `your-handle` placeholder in `hub/content.py` (left for now on purpose)
- [ ] Confirm whether the debit card on the savings account needs adding to `FINANCE_ACCOUNTS`

## Cost

| Item | Monthly |
|---|---|
| Droplet (1 GB) | $6.00 |
| Domain | about $1/month (yearly fee spread) |
| Managed database | not used ($0) |
| Backups (DO) | not used ($0) |
| GitHub Actions, GHCR | free for public repos |
