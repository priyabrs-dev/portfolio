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

- **Build on GitHub, run on the VPS.** CI runs tests, builds one image and pushes it to GHCR. The VPS only pulls and restarts. The 1 GB server never builds images.
- **Deploy is gated.** The `deploy` job runs only when repo variable `DEPLOY_ENABLED=true`. It is off until the server is ready.
- **Single-architecture build.** Images are `linux/amd64` only. An ARM server would need `platforms` changed in `.github/workflows/deploy.yml`.
- **SQLite, not a managed database.** One user, one writer. The finance database lives in `/opt/portfolio/data/finance`. Protection is encrypted daily backups (`age`), pulled to the laptop by `rsync`.
- **Pull, not push, for backups.** The server encrypts with the laptop's *public* key and never pushes anywhere. Only the laptop's private key can decrypt.
- **Gmail token isolated.** Only the one-shot `finance-sync` job gets the token and its key. The web container gets neither.
- **Memory.** 2 Gunicorn workers × 4 threads. Do not raise workers above 2 on this droplet.
- **Swap.** Plan to add a 1 GB swap file during setup, as protection against out-of-memory crashes during image pulls and sync runs. Free, unlike a bigger droplet.

## Keys and secrets

| Key | Where it lives | Notes |
|---|---|---|
| Laptop SSH key (`~/.ssh/id_ed25519`) | Laptop only | Added to DigitalOcean and GitHub (`priyabrs`). Never copy the private half. |
| Other computers | Each gets its own key | Added to a GitHub account; one key per machine |
| Age private key (`~/.config/age/finance.key`) | Laptop and a password manager | Without it backups cannot be read |
| Age public key | Server, `/opt/portfolio/backup.env` | Safe on the server |
| GHCR read token (PAT, `read:packages`) | Server, used once in `docker login` | Create on `priyabrs-dev` |
| Deploy key (future) | Server `authorized_keys`; private half in repo secret `DEPLOY_SSH_KEY` | Separate key used only by GitHub Actions |
| `SECRET_KEY`, `ADMIN_PASSWORD_HASH` | Server `.env` | Must be set before the app starts outside debug |
| Gmail token (`token.enc`), `FINANCE_TOKEN_KEY` | Server `secrets/gmail/` and `finance-sync.env` | Copy from the laptop; never commit |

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
- [ ] Finance sync and backup timers, and the Sync now path unit, installed (`systemctl enable --now`)
- [ ] Age backup key created on the laptop, public key added to `backup.env`, restore drill run
- [ ] Repo secrets and variable: `DEPLOY_HOST`, `DEPLOY_USER`, `DEPLOY_SSH_KEY`, `DEPLOY_KNOWN_HOSTS`, `DEPLOY_ENABLED=true`
- [ ] Google Cloud: home page and privacy URLs on the domain; publish the OAuth app before the Testing-mode token expires (around 2026-12-03)
- [ ] Delete the old `ghcr.io/priyabrs/portfolio` package
- [ ] Decide the GitHub link in `hub/content.py`; replace the LinkedIn `your-handle` placeholder
- [ ] Confirm whether the debit card on the savings account needs adding to `FINANCE_ACCOUNTS`

## Cost

| Item | Monthly |
|---|---|
| Droplet (1 GB) | $6.00 |
| Domain | about $1/month (yearly fee spread) |
| Managed database | not used ($0) |
| Backups (DO) | not used ($0) |
| GitHub Actions, GHCR | free for public repos |
