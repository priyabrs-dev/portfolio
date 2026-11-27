"""Gunicorn settings tuned for a 1 vCPU / 1 GB VPS.

2 workers x 4 threads gives 8 concurrent requests. preload_app imports Flask, Dash and
Plotly once in the master so workers share that memory copy-on-write.
"""

import os

bind = os.getenv("GUNICORN_BIND", "0.0.0.0:8000")
worker_class = "gthread"
workers = int(os.getenv("WEB_CONCURRENCY", "2"))
threads = int(os.getenv("GUNICORN_THREADS", "4"))
preload_app = True

# Recycle workers periodically to cap slow memory growth.
max_requests = int(os.getenv("GUNICORN_MAX_REQUESTS", "1000"))
max_requests_jitter = 100

timeout = 60
graceful_timeout = 30
keepalive = 5

if os.path.isdir("/dev/shm"):  # noqa: S108
    worker_tmp_dir = "/dev/shm"  # noqa: S108 - heartbeat file in RAM: avoids stalls on slow VPS disks

# Only Caddy can reach this container (no published port), so trust its forwarded headers.
forwarded_allow_ips = "*"

accesslog = "-"
errorlog = "-"
loglevel = os.getenv("GUNICORN_LOG_LEVEL", "info")
