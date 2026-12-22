#!/bin/bash
# Railway start script for Takhedrology bot.
# Keeps the database and uploads on the persistent Railway volume (DATA_DIR).

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

DATA_DIR="${DATA_DIR:-/data}"
DB_PATH="$DATA_DIR/takhedrology.db"
UPLOADS_DIR="$DATA_DIR/uploads"

mkdir -p "$DATA_DIR" "$UPLOADS_DIR"

# First start: seed the volume from the copy bundled in the repo.
if [ ! -f "$DB_PATH" ]; then
    if [ -f "$SCRIPT_DIR/data/takhedrology.db" ]; then
        echo "Seeding database into $DB_PATH"
        cp "$SCRIPT_DIR/data/takhedrology.db" "$DB_PATH"
    fi
fi
if [ -d "$SCRIPT_DIR/data/uploads" ]; then
    cp -rn "$SCRIPT_DIR/data/uploads/." "$UPLOADS_DIR/" 2>/dev/null || true
fi

export DATABASE_URL="sqlite+aiosqlite:///$DB_PATH"
export MEDIA_UPLOAD_DIR="$UPLOADS_DIR"
export LOG_LEVEL="${LOG_LEVEL:-INFO}"

exec python main.py
