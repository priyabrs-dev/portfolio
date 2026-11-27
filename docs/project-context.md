# Project Context: Personal Web Hub & App Platform

## Overview
A personal website and web application platform to showcase portfolio items and host live Python/Dash utilities. Includes shareable public tools and authenticated private apps.

## Tech Stack
- Backend: Python latest, Flask, Plotly Dash (embedded WSGI sub-mounts & standalone modules)
- Frontend: Jinja2, Tailwind CSS (standalone CLI build), HTMX (for dynamic UI updates without full reloads)
- Production Server: Gunicorn (WSGI) behind Caddy or Nginx (Reverse Proxy with auto-HTTPS)
- Orchestration: Docker & Docker Compose
- Infrastructure Target: 1 vCPU / 1GB–2GB RAM Linux VPS (Ubuntu/Debian) with 2GB swap file enabled

## Architecture Patterns
- Web Routing: Caddy/Nginx handles SSL termination and reverse proxies incoming traffic to local container ports.
- Dash Integration: Dash applications mounted via Flask WSGI (`dash.Dash(server=flask_app, url_base_pathname='/tools/...')`).
- Process Management: Multi-stage Docker containers with Gunicorn running 2 workers per app to conserve memory.

## Design Aesthetic (braydenfriesen.com inspired)
- Theme: Deep dark mode (slate/near-black `#0b0f17`, card containers `#161f30`, subtle borders `#26354a`)
- Accents: Electric Indigo / Violet (`#6366f1` / `#8b5cf6`) and Emerald (`#10b981`) status indicators
- Typography: 'Space Grotesk' for display headers; 'Inter' or system sans for body text
- Components: Clean project cards with live launch tags, tech stack badges, and responsive navigation

## Phased Roadmap
1. Local Development: Flask routing, base Jinja layouts, Tailwind CLI watch pipeline, and Dash tool embedding.
2. Containerization: Dockerfile & docker-compose.yml with production Gunicorn entrypoints.
3. VPS Deployment: Server hardening (UFW, SSH keys, swap file), Docker setup, Git push-to-deploy, Caddy auto-TLS.