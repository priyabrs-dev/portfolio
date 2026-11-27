# portfolio

Personal portfolio and hub for public and private Python/Dash tools.
Flask + Plotly Dash + Tailwind v4 + HTMX, served by Gunicorn behind Caddy on a single small VPS.

## Quick start

```bash
make install              # .venv + dev dependencies
cp .env.example .env      # then set SECRET_KEY; run `make hash-password` for owner login
make css                  # downloads the pinned Tailwind CLI (no Node) and builds CSS
make dev                  # http://127.0.0.1:5000  (run `make css-watch` in a second terminal)
make test lint
```

`make vendor` re-downloads the self-hosted fonts and HTMX (already committed).
`make docker-dev` runs the production stack locally at https://localhost.

## Layout

```
hub/
  __init__.py        create_app(): config, ProxyFix, WhiteNoise, blueprints, Dash mounts
  config.py          Development / Testing / Production config from env vars
  content.py         portfolio copy (name, bio, skills, socials): edit this
  registry.py        loads tools.toml
  auth.py            single-owner login, /auth/verify for Caddy forward_auth
  visibility.py      guards private tool prefixes, noindex for unlisted/private
  extensions.py      rate limiter (in-memory)
  blueprints/        main (/, /healthz, robots.txt), tools (/tools gallery)
  dash_tools/        one package per Dash tool + shared shell & Plotly theme
  services/          pure-Python logic used by tools (unit-tested)
  templates/ static/
tools.toml           tool registry
gunicorn.conf.py  Dockerfile  docker-compose.yml  compose.dev.yml  deploy/Caddyfile
```

## Adding a tool

1. Create `hub/dash_tools/<slug>/__init__.py` exposing `init_dash(server, tool)`.
   Start from `hub/dash_tools/growth/` and use `make_dash_app()` from `_shell.py`
   so the tool gets the site navbar and styles.
2. Register callbacks with `app.callback`, not the global `dash.callback`.
   Global callbacks attach to every Dash app on the server.
3. Add a `[[tool]]` entry to `tools.toml`.

## Visibility

| `visibility` | Gallery | Who can use it |
|---|---|---|
| `public`   | listed | anyone, no login |
| `unlisted` | hidden | anyone with the link (sent with `X-Robots-Tag: noindex`) |
| `private`  | owner only | owner login required for every request under `/tools/<slug>/` |

Public tools are protected by per-IP rate limits on Dash callbacks (`DASH_CALLBACK_RATE`)
and bounded inputs, not by auth.

## Deploy

See [docs/deploy.md](docs/deploy.md). Pushing to `main` runs tests, builds the image in
GitHub Actions and pushes it to GHCR. The VPS only pulls and restarts.
