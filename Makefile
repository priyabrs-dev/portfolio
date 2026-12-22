TAILWIND_VERSION ?= v4.1.11
HTMX_VERSION     ?= 2.0.4
FONTSOURCE_VER   ?= 5

UNAME_S := $(shell uname -s)
UNAME_M := $(shell uname -m)
TW_OS   := $(if $(filter Darwin,$(UNAME_S)),macos,linux)
TW_ARCH := $(if $(filter x86_64 amd64,$(UNAME_M)),x64,arm64)

VENV     := .venv
PY       := $(VENV)/bin/python
TAILWIND := bin/tailwindcss
CSS_IN   := hub/static/css/input.css
CSS_OUT  := hub/static/dist/output.css
FONTS    := hub/static/fonts

.PHONY: install tailwind vendor css css-watch dev test lint hash-password docker-dev clean \
	finance-key auth-gmail finance-migrate sync-finance finance-preview

install: ## Create venv and install dev dependencies
	python3 -m venv $(VENV)
	$(PY) -m pip install -U pip
	$(PY) -m pip install -r requirements-dev.txt

$(TAILWIND):
	mkdir -p bin
	curl -fsSL -o $@ https://github.com/tailwindlabs/tailwindcss/releases/download/$(TAILWIND_VERSION)/tailwindcss-$(TW_OS)-$(TW_ARCH)
	chmod +x $@

tailwind: $(TAILWIND) ## Download the pinned Tailwind standalone CLI into bin/

vendor: ## Download self-hosted fonts and HTMX (commit the results)
	curl -fsSL -o hub/static/js/htmx.min.js https://cdn.jsdelivr.net/npm/htmx.org@$(HTMX_VERSION)/dist/htmx.min.js
	curl -fsSL -o $(FONTS)/inter-latin-wght-normal.woff2 https://cdn.jsdelivr.net/npm/@fontsource-variable/inter@$(FONTSOURCE_VER)/files/inter-latin-wght-normal.woff2
	curl -fsSL -o $(FONTS)/space-grotesk-latin-wght-normal.woff2 https://cdn.jsdelivr.net/npm/@fontsource-variable/space-grotesk@$(FONTSOURCE_VER)/files/space-grotesk-latin-wght-normal.woff2

css: $(TAILWIND) ## Build minified CSS
	$(TAILWIND) -i $(CSS_IN) -o $(CSS_OUT) --minify

css-watch: $(TAILWIND) ## Rebuild CSS on template changes
	$(TAILWIND) -i $(CSS_IN) -o $(CSS_OUT) --watch

dev: ## Run Flask with reload (run `make css-watch` in another terminal)
	$(VENV)/bin/flask --app wsgi run --debug

test: ## Run the test suite
	$(VENV)/bin/pytest

lint:
	$(VENV)/bin/ruff check .

hash-password: ## Print an ADMIN_PASSWORD_HASH line for .env
	@$(PY) -c "import getpass; from werkzeug.security import generate_password_hash as h; print(\"ADMIN_PASSWORD_HASH='\" + h(getpass.getpass('Owner password: '), method='pbkdf2:sha256') + \"'\")"

# ---------- Finance tool (see docs/finance.md) ----------
# Local runs read FINANCE_TOKEN_KEY from finance-sync.env if present (never from .env).
FINANCE_ENV := $(if $(wildcard finance-sync.env),set -a && . ./finance-sync.env && set +a &&,)
FINANCE_LOCAL := FINANCE_DATA_DIR= FINANCE_TOKEN_FILE=secrets/gmail/token.enc

finance-key: ## Print a new FINANCE_TOKEN_KEY (put it in finance-sync.env)
	@$(PY) -m hub.finance_sync keygen

auth-gmail: ## One-time Gmail consent: make auth-gmail CLIENT_SECRETS=path/to/client_secret.json
	@test -n "$(CLIENT_SECRETS)" || (echo "usage: make auth-gmail CLIENT_SECRETS=path/to/client.json" && exit 2)
	@$(FINANCE_ENV) $(FINANCE_LOCAL) $(PY) -m hub.finance_sync auth --client-secrets "$(CLIENT_SECRETS)"

finance-migrate: ## Create/upgrade instance/finance/finance.db
	@$(FINANCE_LOCAL) $(PY) -m hub.finance_sync migrate

sync-finance: ## Sync HDFC alerts into the local DB (SINCE=YYYY-MM-DD to backfill)
	@$(FINANCE_ENV) $(FINANCE_LOCAL) $(PY) -m hub.finance_sync sync $(if $(SINCE),--since $(SINCE),)

finance-preview: ## Dashboard on your saved sample emails (separate DB, no Gmail needed)
	@FINANCE_DATA_DIR=instance/finance-preview $(PY) -m hub.finance_sync import-eml instance/finance/samples
	FINANCE_DATA_DIR=instance/finance-preview $(VENV)/bin/flask --app wsgi run --debug

docker-dev: ## Production-like stack on https://localhost
	docker compose -f docker-compose.yml -f compose.dev.yml up --build

clean:
	rm -rf $(CSS_OUT) .pytest_cache .ruff_cache
