#!/bin/bash
# =============================================================================
# Takhedrology Project Status — READ-ONLY
# =============================================================================
# This command NEVER modifies the project, database, or any files.
# Safe to run at any time.
# =============================================================================

set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$PROJECT_DIR"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
BOLD='\033[1m'
NC='\033[0m'

section() { echo -e "\n${CYAN}━━━ $1 ━━━${NC}"; }
ok()      { echo -e "  ${GREEN}✓${NC} $1"; }
warn()    { echo -e "  ${YELLOW}⚠${NC} $1"; }
fail()    { echo -e "  ${RED}✗${NC} $1"; }
info()    { echo -e "  ${BOLD}$1${NC} ${2:-}"; }

echo -e "${BOLD}Takhedrology Project Status${NC}"
echo -e "Generated: $(date '+%Y-%m-%d %H:%M:%S %Z')"

# ── 1. Project Location ──────────────────────────────────────────────────────
section "Project Location"
info "Path:" "$PROJECT_DIR"
if [ -f "$PROJECT_DIR/main.py" ] && [ -d "$PROJECT_DIR/src" ]; then
    ok "Valid Takhedrology project"
else
    fail "NOT a valid Takhedrology project directory"
fi

# ── 2. Git Repository ────────────────────────────────────────────────────────
section "Git Repository"
if git rev-parse --git-dir >/dev/null 2>&1; then
    ok "Git repository"
    BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "unknown")
    HEAD=$(git rev-parse --short HEAD 2>/dev/null || echo "unknown")
    FULL_HEAD=$(git rev-parse HEAD 2>/dev/null || echo "unknown")
    LATEST_MSG=$(git log -1 --format="%s" 2>/dev/null || echo "unknown")
    LATEST_DATE=$(git log -1 --format="%ai" 2>/dev/null || echo "unknown")
    info "Branch:" "$BRANCH"
    info "HEAD:" "$HEAD — $LATEST_MSG"
    info "Date:" "$LATEST_DATE"

    # Check for verified checkpoint in PROJECT_STATE.md
    if [ -f PROJECT_STATE.md ]; then
        VERIFIED=$(grep -oP '(?<=latest_verified_checkpoint: )[a-f0-9]+' PROJECT_STATE.md 2>/dev/null || echo "")
        if [ -n "$VERIFIED" ]; then
            info "Verified checkpoint:" "${VERIFIED:0:7}"
            if [[ "$FULL_HEAD" == "$VERIFIED"* ]]; then
                ok "HEAD matches verified checkpoint"
            else
                warn "HEAD does NOT match verified checkpoint (${VERIFIED:0:7})"
            fi
        fi
    fi

    # Working tree status
    MODIFIED_COUNT=$(git diff --name-only 2>/dev/null | wc -l | tr -d ' ')
    STAGED_COUNT=$(git diff --cached --name-only 2>/dev/null | wc -l | tr -d ' ')
    UNTRACKED_COUNT=$(git ls-files --others --exclude-standard 2>/dev/null | wc -l | tr -d ' ')
    info "Modified files:" "$MODIFIED_COUNT"
    info "Staged files:" "$STAGED_COUNT"
    info "Untracked files:" "$UNTRACKED_COUNT"

    if [ "$MODIFIED_COUNT" -eq 0 ] && [ "$STAGED_COUNT" -eq 0 ]; then
        ok "Working tree is clean"
    else
        warn "Uncommitted changes present"
    fi
else
    fail "NOT a Git repository"
fi

# ── 3. Database ──────────────────────────────────────────────────────────────
section "Database"
DB_PATH="$PROJECT_DIR/data/takhedrology.db"
if [ -f "$DB_PATH" ]; then
    DB_SIZE=$(du -h "$DB_PATH" | cut -f1)
    DB_SIZE_BYTES=$(stat -c%s "$DB_PATH" 2>/dev/null || stat -f%z "$DB_PATH" 2>/dev/null || echo "unknown")
    DB_MTIME=$(stat -c '%y' "$DB_PATH" 2>/dev/null | cut -d. -f1 || stat -f '%Sm' "$DB_PATH" 2>/dev/null || echo "unknown")
    ok "Database exists"
    info "Path:" "$DB_PATH"
    info "Size:" "$DB_SIZE ($DB_SIZE_BYTES bytes)"
    info "Last modified:" "$DB_MTIME"

    # Check for WAL/SHM files
    if [ -f "$DB_PATH-wal" ] || [ -f "$DB_PATH-shm" ]; then
        warn "WAL/SHM files present (database may be in use)"
    fi
else
    fail "Database NOT found at $DB_PATH"
fi

# ── 4. Migrations ────────────────────────────────────────────────────────────
section "Migrations"
if [ -f "$PROJECT_DIR/alembic.ini" ] && [ -d "$PROJECT_DIR/migrations/versions" ]; then
    ok "Alembic configured"
    if [ -f "$DB_PATH" ]; then
        ALEMBIC_VER=$(timeout 5 sqlite3 "$DB_PATH" "SELECT version_num FROM alembic_version LIMIT 1;" 2>/dev/null || echo "")
        if [ -n "$ALEMBIC_VER" ]; then
            info "Current revision:" "$ALEMBIC_VER"
        else
            warn "No migration stamp found in database"
        fi
    fi
    MIGRATION_COUNT=$(ls -1 "$PROJECT_DIR/migrations/versions/"*.py 2>/dev/null | wc -l | tr -d ' ')
    info "Migration files:" "$MIGRATION_COUNT"
else
    warn "Alembic not configured or no migrations directory"
fi

# ── 5. Python Environment ────────────────────────────────────────────────────
section "Python Environment"
if [ -f "$PROJECT_DIR/.venv/bin/python" ]; then
    PYTHON_VERSION=$("$PROJECT_DIR/.venv/bin/python" --version 2>&1 || echo "unknown")
    ok "Virtual environment exists"
    info "Python:" "$PYTHON_VERSION"
else
    fail "Virtual environment NOT found at .venv/"
fi

# ── 6. Environment Configuration ─────────────────────────────────────────────
section "Environment Configuration"
if [ -f "$PROJECT_DIR/.env" ]; then
    ok ".env file exists"
    # Check required variables WITHOUT printing values
    if grep -q "BOT_TOKEN" "$PROJECT_DIR/.env" 2>/dev/null; then
        BOT_TOKEN_LEN=$(grep "^BOT_TOKEN" "$PROJECT_DIR/.env" | cut -d= -f2 | wc -c)
        if [ "$BOT_TOKEN_LEN" -gt 5 ]; then
            ok "BOT_TOKEN configured"
        else
            warn "BOT_TOKEN appears empty or too short"
        fi
    else
        warn "BOT_TOKEN not found in .env"
    fi

    if grep -q "ADMIN_IDS" "$PROJECT_DIR/.env" 2>/dev/null; then
        ok "ADMIN_IDS configured"
    else
        warn "ADMIN_IDS not found in .env"
    fi

    if grep -q "DATABASE_URL" "$PROJECT_DIR/.env" 2>/dev/null; then
        ok "DATABASE_URL configured"
    else
        info "DATABASE_URL:" "using default (sqlite+aiosqlite:///data/takhedrology.db)"
    fi
else
    fail ".env file NOT found — copy .env.example to .env"
    if [ -f "$PROJECT_DIR/.env.example" ]; then
        info ".env.example:" "available"
    fi
fi

# ── 7. Bot Process ───────────────────────────────────────────────────────────
section "Bot Process"
PIDFILE="/tmp/takhedrology.pid"
TAKHEDROLOGY_PIDS=$(pgrep -f "$PROJECT_DIR/main.py" 2>/dev/null || echo "")
if [ -n "$TAKHEDROLOGY_PIDS" ]; then
    PID_COUNT=$(echo "$TAKHEDROLOGY_PIDS" | wc -l | tr -d ' ')
    ok "Bot process running (PID: $TAKHEDROLOGY_PIDS)"
    if [ "$PID_COUNT" -gt 1 ]; then
        warn "Multiple bot instances detected! This may cause conflicts."
    fi
else
    info "Bot:" "NOT running"
fi

if [ -f "$PIDFILE" ]; then
    STALE_PID=$(cat "$PIDFILE" 2>/dev/null || echo "")
    if [ -n "$STALE_PID" ] && kill -0 "$STALE_PID" 2>/dev/null; then
        ok "PID file is valid (PID $STALE_PID)"
    else
        warn "PID file exists but process $STALE_PID is not running (stale)"
    fi
else
    info "PID file:" "not present"
fi

# ── 8. Latest Backup ─────────────────────────────────────────────────────────
section "Latest Backup"
BACKUP_DIR="$PROJECT_DIR/backups"
if [ -d "$BACKUP_DIR" ]; then
    LATEST_BACKUP=$(ls -1dt "$BACKUP_DIR"/*/ 2>/dev/null | head -1 || echo "")
    if [ -n "$LATEST_BACKUP" ]; then
        BACKUP_NAME=$(basename "$LATEST_BACKUP")
        BACKUP_SIZE=$(du -sh "$LATEST_BACKUP" 2>/dev/null | cut -f1)
        BACKUP_DATE=$(stat -c '%y' "$LATEST_BACKUP" 2>/dev/null | cut -d. -f1 || echo "unknown")
        ok "Latest backup: $BACKUP_NAME ($BACKUP_SIZE)"
        info "Created:" "$BACKUP_DATE"
        if [ -f "$LATEST_BACKUP/metadata.txt" ]; then
            info "Checkpoint:" "$(grep 'checkpoint:' "$LATEST_BACKUP/metadata.txt" 2>/dev/null | cut -d: -f2 | tr -d ' ' || echo 'unknown')"
        fi
    else
        info "Backups:" "directory exists but empty"
    fi
else
    info "Backups:" "no backup directory"
fi

# ── 9. Test Suite ────────────────────────────────────────────────────────────
section "Test Suite"
TEST_COUNT=$(ls -1 "$PROJECT_DIR"/tests/test_*.py 2>/dev/null | wc -l | tr -d ' ')
info "Test files:" "$TEST_COUNT"
info "Run:" "pytest -q (to verify tests pass)"

# ── Summary ──────────────────────────────────────────────────────────────────
section "Summary"
READY=true
if [ ! -f "$PROJECT_DIR/main.py" ]; then READY=false; fi
if [ ! -f "$DB_PATH" ]; then READY=false; fi
if [ ! -f "$PROJECT_DIR/.env" ]; then READY=false; fi
if [ ! -d "$PROJECT_DIR/.venv" ]; then READY=false; fi

if $READY; then
    ok "Project is ready for development"
else
    fail "Project has issues that need attention"
fi

echo ""
