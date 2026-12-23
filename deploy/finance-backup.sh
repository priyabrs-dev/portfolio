#!/usr/bin/env bash
# Consistent SQLite copy -> age-encrypted to a public key -> 14-day retention.
# The VPS holds only the public key, and pushes nowhere: pull backups from your laptop:
#   rsync -av deploy@HOST:/opt/portfolio/backups/finance/ backups/finance/   (from the repo root)
set -euo pipefail
cd /opt/portfolio

: "${AGE_RECIPIENT:?set AGE_RECIPIENT (age public key) in /opt/portfolio/backup.env}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
PLAIN="data/finance/.backup-${STAMP}.db"   # inside the 0700 data dir, removed below
OUT_DIR="backups/finance"
umask 077
mkdir -p "$OUT_DIR"
trap 'rm -f "$PLAIN"' EXIT

docker compose --profile jobs run --rm finance-sync \
  python -m hub.finance_sync backup --out "/data/finance/.backup-${STAMP}.db"

age -r "$AGE_RECIPIENT" -o "${OUT_DIR}/finance-${STAMP}.db.age" "$PLAIN"
chown "${BACKUP_OWNER:-deploy}:" "${OUT_DIR}/finance-${STAMP}.db.age"  # encrypted: safe to hand back
find "$OUT_DIR" -name 'finance-*.db.age' -mtime "+${RETENTION_DAYS}" -delete
echo "backup ok: ${OUT_DIR}/finance-${STAMP}.db.age"
