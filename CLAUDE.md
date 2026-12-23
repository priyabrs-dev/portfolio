# CLAUDE.md - Personal Hub & App Platform

## Project Overview
Personal portfolio plus a hub for public, unlisted and private Python/Plotly Dash tools.
Flask app factory (`hub/`) with Dash apps embedded at `/tools/<slug>/`, served by Gunicorn behind Caddy on one small VPS.

## Core Commands
Use the Makefile; it pins tool versions and paths.
- **Setup:** `make install` (creates `.venv`, installs `requirements-dev.txt`), then `cp .env.example .env`
- **Run locally:** `make dev` → `flask --app wsgi run --debug` at http://127.0.0.1:5000
- **CSS watch / build:** `make css-watch` (second terminal) / `make css` (minified). Uses the Tailwind v4 standalone CLI in `bin/tailwindcss`, downloaded by `make tailwind`. There is no Node or npm.
- **Test / lint:** `make test` (pytest), `make lint` (`ruff check .`). CI runs both; keep them green.
- **Finance tool:** `make finance-key`, `make auth-gmail CLIENT_SECRETS=…`, `make sync-finance [SINCE=YYYY-MM-DD]`, `make finance-migrate`, `make finance-preview` (see `docs/finance.md`)
- **Owner password hash:** `make hash-password` (paste the line into `.env`, keeping the single quotes)
- **Vendor assets:** `make vendor` re-downloads HTMX and the self-hosted fonts (already committed)
- **Local Gunicorn:** `.venv/bin/gunicorn -c gunicorn.conf.py wsgi:app` (binds `0.0.0.0:8000`). This does not read `.env`; export the variables first.
- **Prod-like stack:** `make docker-dev` (Compose + `compose.dev.yml`, https://localhost)
- **Stop stack:** `docker compose down`

## Architecture & Framework Rules
- **Runtime:** Python 3.15 (`.venv`, Docker `python:3.15-slim`, CI). `pyproject.toml` allows `>=3.13`; ruff targets `py313`, so don't use 3.14+-only syntax unless that target is raised.
- **Entry point:** `wsgi.py` → `hub.create_app()`. There is no `app.py`.
- **Flask:** Blueprints in `hub/blueprints/` own all HTML pages. Config classes live in `hub/config.py`, selected by `FLASK_CONFIG`.
- **Dash:** Each tool is a package at `hub/dash_tools/<slug_with_underscores>/` exposing `init_dash(server, tool)`. Build the app with `make_dash_app()` from `hub/dash_tools/_shell.py`; it sets `routes_pathname_prefix`/`requests_pathname_prefix` to the tool prefix and applies the shared site shell. Don't construct `dash.Dash(...)` yourself.
  - Register callbacks with `app.callback`, never the global `dash.callback` (several Dash apps share one server).
  - Dash tools must not import from `hub/blueprints/`.
- **Pure logic:** Put computation in `hub/services/` with no Flask or Dash imports, so it is unit-testable.
- **Registry:** `tools.toml` is the single source of truth for hosted tools (parsed by `hub/registry.py`). To add a Dash tool, create the package and add a `[[tool]]` entry.
- **Site copy:** Name, bio, skills and socials are in `hub/content.py`, not in templates.
- **Frontend:** Jinja2 + Tailwind utilities + HTMX only. Do not add React, Vue, Node, npm, Webpack or Vite. HTMX partials render when the `HX-Request` header is set (see `blueprints/tools.py`).
- **Static URLs:** Use the Jinja `asset_url()` helper (cache-busted with `GIT_SHA`), not raw `url_for('static', ...)`.

## Design System & Styling
- **Aesthetic:** Minimal dark developer portfolio.
- **Tokens:** Defined in the Tailwind v4 `@theme` block in `hub/static/css/input.css`. Use the utilities (`bg-bg`, `bg-surface`, `border-border`, `text-accent`, `text-muted`, `font-display`, …), not hex literals.
  - bg `#0b0f17` · surface `#161f30` · surface-hover `#1c273b` · border `#26354a`
  - accent `#6366f1` · accent-soft `#818cf8` · accent-2 `#8b5cf6` · live `#10b981`
  - fg `#f8fafc` · muted `#94a3b8`
- **Typography:** `font-display` = Space Grotesk (headings), `font-sans` = Inter (body). Both are self-hosted woff2 files in `hub/static/fonts/`; no Google Fonts.
- **Named classes, not utility strings:** In Dash layouts, use semantic classes from the `@layer components` block in `input.css` (`card`, `tool-page`, `tool-layout`, `stat-grid`, `label`, `input`, …) instead of long Tailwind strings. Before writing a layout, read that block and reuse an existing class; add a new one there only if nothing fits. In Tailwind v4, `@apply` can't use other custom classes, so compose them in `className` (e.g. `"card tool-controls"`).
- **Dash layout style:** Assign each section of a layout to a named variable, then assemble them at the end, rather than nesting `html.Div(...)` calls (see `hub/dash_tools/growth/layout.py`).
- **Plotly charts:** Use the `hub` Plotly template from `hub/dash_tools/theme.py`.
- **CSS workflow:** Edit only `hub/static/css/input.css` and templates. `hub/static/dist/output.css` is a gitignored build artifact; never edit it. Tailwind scans only `hub/templates` and `hub/dash_tools` (`@source`), so classes used anywhere else won't be generated.

## App Visibility & Security
- **Visibility:** Every tool in `tools.toml` has `visibility = "public" | "unlisted" | "private"`. There is no boolean flag.
  - `public`: listed in the gallery, no login; protected by per-IP rate limits.
  - `unlisted`: reachable by link only, hidden from the gallery, sent with `X-Robots-Tag: noindex`.
  - `private`: hidden from the gallery unless the owner is logged in. `hub/visibility.py` guards every request under the tool prefix: GET pages redirect to `/login`, `_dash-*`/HTMX/non-GET requests get `401`.
- **Auth:** One owner account (`ADMIN_PASSWORD_HASH`, werkzeug pbkdf2). `/auth/verify` returns 200/401 for Caddy `forward_auth` on container tools. `/logout` is POST-only.
- **CSRF:** There is no global `CSRFProtect`. CSRF is checked per form via Flask-WTF `FlaskForm`, so any new POST endpoint must validate a `FlaskForm` (render `{{ form.csrf_token }}`).
- **Rate limits:** Flask-Limiter with `memory://` storage, so limits are counted per Gunicorn worker. The default limit applies only to Dash callback POSTs (`DASH_CALLBACK_RATE`); login has `LOGIN_RATE`.
- **Secrets:** Everything comes from environment variables. Never hardcode secrets.
  - Locally, `.env` is loaded only by the `flask` CLI (python-dotenv is a dev dependency). There is no `load_dotenv()` call in the code.
  - In Docker, Compose injects `.env`, and the image forces `FLASK_CONFIG=production`.
  - `create_app()` refuses to start with the dev `SECRET_KEY` outside debug/testing.
  - `.env` and `docs/context/` are gitignored; keep them out of commits.
  - **Private files stay in the repo folder, gitignored:** keys and tokens in `secrets/`, backups in `backups/`, private notes in `docs/context/`. Don't put them in `~` or `~/Downloads`. When adding one, add a row to "Private files on the laptop" in `docs/infrastructure.md` and check it with `git check-ignore`.

## Finance Tool (private, `/tools/finance/`)
Runbook: `docs/finance.md`.
- **Layers:**
  - `hub/services/finance/`: pure parsing, categorizing and SQLite. No Flask, Dash, Google or network imports; a test enforces this.
  - `hub/finance_sync/`: the Gmail sync CLI (`python -m hub.finance_sync …`). The **only** place Google libraries are imported.
  - `hub/dash_tools/finance/`: the dashboard.
- **Isolation:** The web app must never import `hub.finance_sync` or `google.*` (enforced by `test_web_app_does_not_import_google_libraries`). The web container gets neither the Gmail token nor `FINANCE_TOKEN_KEY`; those go only to the `finance-sync` Compose job via `finance-sync.env`.
- **Data:** SQLite at `FINANCE_DATA_DIR` (locally `instance/finance/`; in Docker, `/data/finance` bind-mounted from `./data/finance`). Never put data under `hub/`, which is copied into the image.
- **SQLite rules:**
  - Open a connection per callback with `db.connect()`; never at import time.
  - Write in `db.write_txn()` blocks.
  - Only the sync CLI runs `db.migrate()`; the web app shows an empty state on a missing DB or a schema mismatch.
  - Schema changes go in a new entry in `db.MIGRATIONS`.
- **Schema:** Version is `db.SCHEMA_VERSION` (currently 2: v2 added the `skipped_info` status and `labels`). Never edit a shipped migration; append a new one.
- **Preview:** `make finance-preview` loads `.eml` files from `instance/finance/samples/` into a separate `instance/finance-preview/` DB. Never import `.eml` files into the real DB (ids differ from Gmail's, so syncing later would double-count).
- **Privacy:** Never store or log email bodies, balances or OTPs. Outcomes and errors carry ids and reasons only. Money is integer paise (`amount_minor`). Parser test fixtures are synthetic; real samples live only in gitignored `instance/finance/samples/`.

## Performance & VPS Hardware Guardrails
- **Host target:** 1 vCPU / 1 GB RAM Linux VPS. Compose limits: hub 450 MB, Caddy 96 MB.
- **Gunicorn:** `gunicorn.conf.py` runs `gthread` with 2 workers × 4 threads, `preload_app`, and `max_requests` recycling. Don't raise workers above 2. Prefer threads, and keep module-level state thread-safe.
- **Memory:** Dash callbacks must not cache full datasets in globals or module scope. Load, compute and return per request, and drop intermediate DataFrames promptly. Put heavy tools in their own container (`kind = "container"`, see the `tool-heavy` template in `docker-compose.yml`).
- **Filesystem:** The hub container is `read_only` with only `/tmp` writable (tmpfs). Don't write to disk elsewhere at runtime.
- **Static assets:** In production, WhiteNoise serves `hub/static` from inside the app with 1-year cache headers, and Caddy only reverse-proxies (with compression). Keep static files small. Don't add Caddy `file_server` rules unless you also share the files into the Caddy container.

## Deployment
Push to `main` → CI (ruff + pytest) → image pushed to GHCR (`:sha`, `:latest`, linux/amd64) → optional SSH `docker compose pull/up` in `/opt/portfolio`, gated by repo var `DEPLOY_ENABLED=true`. Full guide: `docs/deploy.md`.

**Decision log:** `docs/context/decisions.md` (private, gitignored) records why the infrastructure is the way it is. Read it before proposing infrastructure, security or deployment changes. When the user makes such a decision, add an entry in the same change, in the format at the top of that file.
