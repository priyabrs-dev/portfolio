"""Gmail -> SQLite sync worker for the finance tool.

Run as a one-shot job: `python -m hub.finance_sync sync` (see docs/finance.md).
This is the ONLY package allowed to import Google libraries; the web app never imports
it (a test enforces that), so the web container needs neither the token nor its key.
"""
