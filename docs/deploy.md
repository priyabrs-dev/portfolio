# Deploying to a small VPS

Target: 1 vCPU / 1 GB Ubuntu 24.04 (a $6 DigitalOcean droplet). The VPS never builds images.
GitHub Actions builds them and the server only pulls. Why the server is set up this way:
[infrastructure.md](infrastructure.md).

## 1. One-time server setup

As root on a fresh server, create a non-root user that logs in with your SSH key:

```bash
apt update && apt upgrade -y
adduser deploy && usermod -aG sudo deploy
rsync --archive --chown=deploy:deploy ~/.ssh /home/deploy
```

Check `ssh deploy@HOST` works from a second terminal before going on. Do everything below as
`deploy`.

Key-only SSH, no root login. Use a drop-in file: cloud images ship
`/etc/ssh/sshd_config.d/50-cloud-init.conf`, which can turn password login back on, and
sshd uses the first value it reads, so `00-` wins.

```bash
printf 'PasswordAuthentication no\nPermitRootLogin no\n' | sudo tee /etc/ssh/sshd_config.d/00-hardening.conf
sudo sshd -t && sudo systemctl restart ssh
sudo sshd -T | grep -E '^(passwordauthentication|permitrootlogin)'   # both should say "no"
```

Keep the current session open and test a new login before closing it.

Firewall and automatic security updates (Ubuntu images usually have the latter already):

```bash
sudo apt install -y ufw unattended-upgrades
sudo ufw allow OpenSSH && sudo ufw allow 80/tcp && sudo ufw allow 443/tcp && sudo ufw allow 443/udp
sudo ufw enable
```

1 GB swap, used only when RAM is nearly full:

```bash
sudo fallocate -l 1G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
echo 'vm.swappiness=10' | sudo tee /etc/sysctl.d/99-swap.conf && sudo sysctl --system
```

Docker, from Docker's apt repository:

```bash
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt update
sudo apt install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker deploy   # log out and back in; docker group is root-equivalent
```

If `apt` reports a newer kernel, `sudo reboot` now while nothing is running.

Docker publishes ports past UFW rules. That is fine here because only Caddy publishes ports
(80 and 443); keep it that way when adding services.

## 2. DNS

Point the domain's `A` and `AAAA` records for `@` and `www` at the server. Leave Cloudflare's
proxy off ("DNS only") so Caddy can get its own certificate (see section 5 for proxying).
Check from the laptop: `dig +short example.com` prints the server IP.

## 3. App directory and config

On the server:

```bash
sudo mkdir -p /opt/portfolio/deploy /opt/portfolio/data/finance
sudo chown -R deploy: /opt/portfolio
sudo chown 10001:10001 /opt/portfolio/data/finance && sudo chmod 700 /opt/portfolio/data/finance
```

The hub container runs as uid 10001. Create `data/finance` with that owner before the first
`docker compose up`, otherwise Docker creates it as root and the app cannot read it.

From the laptop:

```bash
scp docker-compose.yml deploy@HOST:/opt/portfolio/
scp deploy/Caddyfile deploy@HOST:/opt/portfolio/deploy/
scp .env.example deploy@HOST:/opt/portfolio/.env
```

Do not copy the laptop's `.env`; it holds development values. Edit the server copy
(`nano /opt/portfolio/.env`, then `chmod 600 /opt/portfolio/.env`) and set:

| Variable | Value |
|---|---|
| `SECRET_KEY` | new random value: `openssl rand -hex 32` on the server |
| `ADMIN_PASSWORD_HASH` | from `make hash-password` on the laptop, in single quotes |
| `SITE_DOMAIN` | the bare domain, e.g. `example.com` |
| `ACME_EMAIL` | an address you read; Let's Encrypt sends expiry warnings there |
| `HUB_IMAGE` | `ghcr.io/<owner>/<repo>`, lowercase |
| `FINANCE_ACCOUNTS` | same as the laptop, if the finance tool is used |

`FLASK_CONFIG` and `FINANCE_DATA_DIR` are set by `docker-compose.yml`; leave them as they are.
`BEHIND_CLOUDFLARE` stays `false` unless the proxy is on.

## 4. Image access and first start

GHCR packages start private. Either make the package public (GitHub > the owner's Packages >
portfolio > Package settings > Change visibility), which is fine for a public repo, or log in
once with a read-only token created on the owner account:

```bash
echo <PAT with read:packages> | docker login ghcr.io -u <owner> --password-stdin
```

If you use the finance tool, copy the database (and the Gmail token) first; see
[finance.md](finance.md) section 3. Then start the stack:

```bash
cd /opt/portfolio && docker compose up -d && docker compose logs -f caddy
```

Caddy obtains the TLS certificate on the first request. Check `https://example.com/healthz`.

## 5. Push-to-deploy

Create a keypair used only by GitHub Actions (no passphrase):

```bash
ssh-keygen -t ed25519 -N '' -C github-deploy -f ~/.ssh/portfolio_deploy      # on the laptop
ssh-copy-id -i ~/.ssh/portfolio_deploy.pub deploy@HOST
ssh-keyscan HOST                                                              # for DEPLOY_KNOWN_HOSTS
```

In the GitHub repo settings (as the owner account):

- Secrets: `DEPLOY_HOST`, `DEPLOY_USER` (`deploy`), `DEPLOY_SSH_KEY` (contents of
  `~/.ssh/portfolio_deploy`), and `DEPLOY_KNOWN_HOSTS` (the `ssh-keyscan` output).
- Variable: `DEPLOY_ENABLED=true`.

Each push to `main` then runs tests, builds and pushes `:<sha>` and `:latest`, and finally, on
the server, pulls that image, writes `TAG=<sha>` to `/opt/portfolio/.env` and restarts the stack.
The saved `TAG` keeps the hub and the finance sync job on the same version. It also means a
manual `docker compose pull` stays on that version; delete the `TAG` line to follow `latest`.
Changes to `docker-compose.yml`, the Caddyfile or the systemd units are not deployed this way;
copy those with `scp`.

After saving the secret, delete the private key from the laptop if you do not need it there.

## 6. Optional: Cloudflare proxy

Proxy the DNS records through Cloudflare (orange cloud) and set SSL mode to **Full (strict)**.
Then set `BEHIND_CLOUDFLARE=true` so rate limits key on real visitor IPs.

Next, restrict 80/443 to Cloudflare's IP ranges (https://www.cloudflare.com/ips/). Otherwise
someone can bypass Cloudflare and spoof the `CF-Connecting-IP` header.

## 7. Operations

- Health: point UptimeRobot or Healthchecks.io (free tiers) at `https://SITE/healthz`.
- Memory: `docker stats`. The hub should sit around 150–400 MB under its 450 MB limit.
- Backups: state is the `caddy_data` volume (certificates), `.env`, and, if the finance
  tool is set up, `data/finance/` plus `secrets/gmail/`. The finance DB gets encrypted
  nightly backups; see [finance.md](finance.md).
- Finance tool: one-time Google setup, token copy, timers and the restore drill are in
  [finance.md](finance.md).
- Roll back: set `TAG=<previous full sha>` in the server's `.env`, then `docker compose up -d hub`.
