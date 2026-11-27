# syntax=docker/dockerfile:1.7
ARG PYTHON_VERSION=3.15
ARG TAILWIND_VERSION=v4.1.11

# ---- 1. Build CSS with the Tailwind standalone CLI (no Node) ----------------
FROM debian:bookworm-slim AS css
ARG TAILWIND_VERSION
ARG TARGETARCH
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates curl \
 && rm -rf /var/lib/apt/lists/*
RUN case "$TARGETARCH" in \
      amd64) arch=x64 ;; arm64) arch=arm64 ;; \
      *) echo "Unsupported arch: $TARGETARCH" && exit 1 ;; \
    esac \
 && curl -fsSL -o /usr/local/bin/tailwindcss \
      "https://github.com/tailwindlabs/tailwindcss/releases/download/${TAILWIND_VERSION}/tailwindcss-linux-${arch}" \
 && chmod +x /usr/local/bin/tailwindcss
WORKDIR /build
COPY hub/static/css hub/static/css
COPY hub/templates hub/templates
COPY hub/dash_tools hub/dash_tools
RUN tailwindcss -i hub/static/css/input.css -o hub/static/dist/output.css --minify

# ---- 2. Install Python dependencies into a venv -----------------------------
FROM python:${PYTHON_VERSION}-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
RUN python -m venv /venv
COPY requirements.txt .
RUN /venv/bin/pip install -r requirements.txt

# ---- 3. Slim runtime ---------------------------------------------------------
FROM python:${PYTHON_VERSION}-slim AS runtime
ARG GIT_SHA=dev
ENV PATH="/venv/bin:$PATH" \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    FLASK_CONFIG=production \
    GIT_SHA=${GIT_SHA}
RUN useradd --system --uid 10001 --no-create-home app
WORKDIR /app
COPY --from=builder /venv /venv
COPY wsgi.py gunicorn.conf.py tools.toml ./
COPY hub hub
COPY --from=css /build/hub/static/dist hub/static/dist
RUN python -m compileall -q hub
USER app
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=4)" || exit 1
CMD ["gunicorn", "-c", "gunicorn.conf.py", "wsgi:app"]
