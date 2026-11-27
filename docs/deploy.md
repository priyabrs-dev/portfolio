# Deploying to a $5 VPS

Target: 1 vCPU / 1 GB Ubuntu or Debian. The VPS never builds images. GitHub Actions builds
them and the server only pulls.

## 1. One-time server setup

```bash
# As root on a fresh server
adduser deploy && usermod -aG sudo deploy
mkdir -p /home/deploy/.ssh && cp ~/.ssh/authorized_keys /home/deploy/.ssh/ && chown -R deploy: /home/deploy/.ssh

# Key-only SSH
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/; s/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
systemctl restart ssh

# Firewall
apt update && apt install -y ufw unattended-upgrades
ufw allow OpenSSH && ufw allow 80/tcp && ufw allow 443/tcp && ufw allow 443/udp && ufw enable

# 2 GB swap
fallocate -l 2G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile
echo '/swapfile none swap sw 0 0' >> /etc/fstab
echo 'vm.swappiness=10' > /etc/sysctl.d/99-swap.conf && sysctl --system

# Docker
curl -fsSL https://get.docker.com | sh && usermod -aG docker deploy
```

Docker publishes ports past UFW rules. That is fine here because only Caddy publishes 80 and 443.

## 2. App directory

```bash
sudo mkdir -p /opt/portfolio/deploy && sudo chown -R deploy: /opt/portfolio
# Copy from the repo: docker-compose.yml, deploy/Caddyfile, and a filled-in .env
scp docker-compose.yml deploy@HOST:/opt/portfolio/
scp deploy/Caddyfile deploy@HOST:/opt/portfolio/deploy/
scp .env.production deploy@HOST:/opt/portfolio/.env
```

In the server `.env`, set `SECRET_KEY`, `ADMIN_PASSWORD_HASH` (single quotes), `SITE_DOMAIN`,
`ACME_EMAIL`, and `HUB_IMAGE=ghcr.io/<owner>/<repo>` (lowercase).

If the GHCR package is private, log in once on the server with a read-only token:
`echo <PAT with read:packages> | docker login ghcr.io -u <user> --password-stdin`.
Alternatively, make the package public in its GitHub settings.

Point the domain's A (and AAAA) record at the server, then start the stack:

```bash
cd /opt/portfolio && docker compose up -d && docker compose logs -f caddy
```

Caddy obtains the TLS certificate on first request.

## 3. Push-to-deploy

In the GitHub repo settings:

- Secrets: `DEPLOY_HOST`, `DEPLOY_USER` (deploy), `DEPLOY_SSH_KEY` (private key of a
  dedicated deploy keypair), and `DEPLOY_KNOWN_HOSTS` (output of `ssh-keyscan HOST`).
- Variable: `DEPLOY_ENABLED=true`.

Each push to `main` then runs tests, builds and pushes `:<sha>` and `:latest`, and finally runs
`docker compose pull hub && docker compose up -d` on the server.

## 4. Optional: Cloudflare (free)

Proxy the DNS record through Cloudflare (orange cloud) and set SSL mode to **Full (strict)**.
Then set `BEHIND_CLOUDFLARE=true` so rate limits key on real visitor IPs.

Next, restrict 80/443 to Cloudflare's IP ranges (https://www.cloudflare.com/ips/). Otherwise
someone can bypass Cloudflare and spoof the `CF-Connecting-IP` header.

## 5. Operations

- Health: point UptimeRobot or Healthchecks.io (free tiers) at `https://SITE/healthz`.
- Memory: `docker stats`. The hub should sit around 150–400 MB under its 450 MB limit.
- Backups: state is the `caddy_data` volume (certificates), `.env`, and, if the finance
  tool is set up, `data/finance/` plus `secrets/gmail/`. The finance DB gets encrypted
  nightly backups; see [finance.md](finance.md).
- Finance tool: one-time Google setup, token copy, timers and the restore drill are in
  [finance.md](finance.md).
- Roll back: `TAG=<previous sha> docker compose up -d hub`.
