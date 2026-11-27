"""Personal finance core: pure parsing, categorization and SQLite storage.

No Flask, Dash, Google or network imports here (enforced by tests). The Gmail sync
worker lives in `hub.finance_sync`; the dashboard in `hub.dash_tools.finance`.
"""
