#!/bin/bash
# =============================================================================
# Takhedrology Project Recovery — SAFE BY DEFAULT
# =============================================================================
# Default behavior: inspect and report ONLY.
# NEVER modifies the project, database, or any files unless explicitly requested.
#
# Usage:
#   ./project_recover.sh              # Inspect and report (safe)
#   ./project_recover.sh --restore    # Restore from latest backup (DANGEROUS)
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

# Parse arguments
RESTORE_MODE=false
if [ "${1:-}" = "--restore" ]; then
    RESTORE_MODE=true
fi

# ── RESTORE MODE ─────────────────────────────────────────────────────────────
if $RESTORE_MODE; then
    echo -e "${RED}${BOLD}╔══════════════════════════════════════════════╗${NC}"
    echo -e "${RED}${BOLD}║  RESTORE MODE — THIS WILL OVERWRITE FILES   ║${NC}"
    echo -e "${RED}${BOLD}╚══════════════════════════════════════════════╝${NC}"

    BACKUP_DIR="$PROJECT_DIR/backups"
    if [ ! -d "$BACKUP_DIR" ]; then
        fail "No backups directory found"
        exit 1
    fi

    LATEST_BACKUP=$(ls -1dt "$BACKUP_DIR"/*/ 2>/dev/null | head -1 || echo "")
    if [ -z "$LATEST_BACKUP" ]; then
        fail "No backups available"
        exit 1
    fi

    BACKUP_NAME=$(basename "$LATEST_BACKUP")
    info "Latest backup:" "$BACKUP_NAME"

    if [ -f "$LATEST_BACKUP/metadata.txt" ]; then
        echo ""
        echo "Backup metadata:"
        cat "$LATEST_BACKUP/metadata.txt"
        echo ""
    fi

    # Check for uncommitted changes
    if git rev-parse --git-dir >/dev/null 2>&1; then
        DIRTY_COUNT=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')
        if [ "$DIRTY_COUNT" -gt 0 ]; then
            warn "WARNING: $DIRTY_COUNT uncommitted changes exist"
            echo "  These changes will be overwritten by the restore."
            echo "  A safety backup will be created first."
        fi
    fi

    echo ""
    echo -e "${RED}${BOLD}This will overwrite:${NC}"
    echo "  - Source code (from backup)"
    echo "  - Database (from backup)"
    echo "  - Migrations (from backup)"
    echo ""
    echo -e "${YELLOW}A safety backup of the CURRENT state will be created first.${NC}"
    echo ""

    read -p "Are you absolutely sure? Type 'RESTORE' to confirm: " CONFIRM
    if [ "$CONFIRM" != "RESTORE" ]; then
        echo "Restore cancelled."
        exit 0
    fi

    # Create safety backup of current state
    SAFETY_TS=$(date '+%Y-%m-%d_%H%M%S')
    SAFETY_DIR="$PROJECT_DIR/backups/pre_restore_$SAFETY_TS"
    mkdir -p "$SAFETY_DIR"

    echo ""
    info "Creating safety backup:" "$SAFETY_DIR"

    # Backup current database
    if [ -f "$PROJECT_DIR/data/takhedrology.db" ]; then
        cp "$PROJECT_DIR/data/takhedrology.db" "$SAFETY_DIR/takhedrology_pre_restore.db"
        ok "Current database backed up"
    fi

    # Backup current git state
    if git rev-parse --git-dir >/dev/null 2>&1; then
        git diff > "$SAFETY_DIR/uncommitted.patch" 2>/dev/null || true
        git diff --cached > "$SAFETY_DIR/staged.patch" 2>/dev/null || true
        git log -1 --format="%H %s" > "$SAFETY_DIR/current_head.txt"
        ok "Current git state backed up"
    fi

    # Perform restore
    echo ""
    info "Restoring from:" "$BACKUP_NAME"

    # Restore source code
    if [ -f "$LATEST_BACKUP/project.tar.gz" ]; then
        tar -xzf "$LATEST_BACKUP/project.tar.gz" -C "$PROJECT_DIR" 2>/dev/null
        ok "Source code restored"
    fi

    # Restore database
    if [ -f "$LATEST_BACKUP/takhedrology.db" ]; then
        mkdir -p "$PROJECT_DIR/data"
        cp "$LATEST_BACKUP/takhedrology.db" "$PROJECT_DIR/data/takhedrology.db"
        ok "Database restored"
    fi

    # Restore git state if available
    if [ -f "$LATEST_BACKUP/git_checkpoint.txt" ]; then
        CHECKPOINT=$(cat "$LATEST_BACKUP/git_checkpoint.txt")
        if git rev-parse --git-dir >/dev/null 2>&1; then
            git checkout "$CHECKPOINT" 2>/dev/null || warn "Could not checkout checkpoint $CHECKPOINT"
            ok "Git state restored to $CHECKPOINT"
        fi
    fi

    # Re-apply uncommitted changes if they were saved
    if [ -f "$SAFETY_DIR/uncommitted.patch" ] && [ -s "$SAFETY_DIR/uncommitted.patch" ]; then
        git apply "$SAFETY_DIR/uncommitted.patch" 2>/dev/null && ok "Uncommitted changes restored" || warn "Could not restore uncommitted changes (see pre_restore patch)"
    fi

    echo ""
    ok "Restore complete from $BACKUP_NAME"
    info "Safety backup:" "$SAFETY_DIR"
    echo "Run ./project_status.sh to verify the restored state."
    exit 0
fi

# ── INSPECTION MODE (default) ────────────────────────────────────────────────
echo -e "${BOLD}Takhedrology Project Recovery — Inspection${NC}"
echo -e "Generated: $(date '+%Y-%m-%d %H:%M:%S %Z')"

ERRORS=0

# ── 1. Locate canonical project ──────────────────────────────────────────────
section "1. Project Location"
info "Canonical path:" "$PROJECT_DIR"
if [ -f "$PROJECT_DIR/main.py" ] && [ -d "$PROJECT_DIR/src" ]; then
    ok "Valid Takhedrology project found"
else
    fail "NOT a valid Takhedrology project"
    ERRORS=$((ERRORS + 1))
fi

# ── 2. Git repository ───────────────────────────────────────────────────────
section "2. Git Repository"
if git rev-parse --git-dir >/dev/null 2>&1; then
    ok "Git repository verified"
    BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "unknown")
    HEAD_SHORT=$(git rev-parse --short HEAD 2>/dev/null || echo "unknown")
    FULL_HEAD=$(git rev-parse HEAD 2>/dev/null || echo "unknown")
    info "Branch:" "$BRANCH"
    info "HEAD:" "$HEAD_SHORT"

    # Latest 5 commits
    echo ""
    info "Recent commits:" ""
    git log --oneline -5 2>/dev/null | while read -r line; do
        echo "    $line"
    done
else
    fail "NOT a Git repository"
    ERRORS=$((ERRORS + 1))
fi

# ── 3. Verified checkpoint ───────────────────────────────────────────────────
section "3. Verified Checkpoint"
if [ -f PROJECT_STATE.md ]; then
    VERIFIED=$(grep -oP '(?<=latest_verified_checkpoint: )[a-f0-9]+' PROJECT_STATE.md 2>/dev/null || echo "")
    if [ -n "$VERIFIED" ]; then
        info "Verified checkpoint:" "${VERIFIED:0:7}"
        if [[ "${FULL_HEAD:-}" == "$VERIFIED"* ]]; then
            ok "HEAD matches verified checkpoint"
        else
            warn "HEAD ($HEAD_SHORT) does NOT match verified checkpoint (${VERIFIED:0:7})"
        fi
    else
        warn "No verified checkpoint found in PROJECT_STATE.md"
    fi
else
    warn "PROJECT_STATE.md not found"
fi

# ── 4. Working-tree modifications ────────────────────────────────────────────
section "4. Working-Tree Status"
if git rev-parse --git-dir >/dev/null 2>&1; then
    MODIFIED_COUNT=$(git diff --name-only 2>/dev/null | wc -l | tr -d ' ')
    STAGED_COUNT=$(git diff --cached --name-only 2>/dev/null | wc -l | tr -d ' ')
    UNTRACKED_COUNT=$(git ls-files --others --exclude-standard 2>/dev/null | wc -l | tr -d ' ')

    info "Modified files:" "$MODIFIED_COUNT"
    info "Staged files:" "$STAGED_COUNT"
    info "Untracked files:" "$UNTRACKED_COUNT"

    if [ "$MODIFIED_COUNT" -gt 0 ]; then
        echo ""
        warn "Modified files:"
        git diff --name-only 2>/dev/null | while read -r f; do echo "    $f"; done
    fi

    if [ "$UNTRACKED_COUNT" -gt 0 ]; then
        echo ""
        info "Untracked files:"
        git ls-files --others --exclude-standard 2>/dev/null | while read -r f; do echo "    $f"; done
    fi

    if [ "$MODIFIED_COUNT" -eq 0 ] && [ "$STAGED_COUNT" -eq 0 ]; then
        ok "Working tree is clean"
    else
        warn "Uncommitted changes present — consider creating a checkpoint"
    fi
fi

# ── 5. Database ──────────────────────────────────────────────────────────────
section "5. Database"
DB_PATH="$PROJECT_DIR/data/takhedrology.db"
if [ -f "$DB_PATH" ]; then
    DB_SIZE=$(du -h "$DB_PATH" | cut -f1)
    ok "Database exists"
    info "Path:" "$DB_PATH"
    info "Size:" "$DB_SIZE"

    # Check tables
    TABLE_COUNT=$(timeout 5 sqlite3 "$DB_PATH" "SELECT COUNT(*) FROM sqlite_master WHERE type='table';" 2>/dev/null || echo "unknown")
    info "Tables:" "$TABLE_COUNT"

    # Check migration
    ALEMBIC_VER=$(timeout 5 sqlite3 "$DB_PATH" "SELECT version_num FROM alembic_version LIMIT 1;" 2>/dev/null || echo "")
    if [ -n "$ALEMBIC_VER" ]; then
        info "Migration revision:" "$ALEMBIC_VER"
    else
        warn "No migration stamp in database"
    fi
else
    fail "Database NOT found"
    ERRORS=$((ERRORS + 1))
fi

# ── 6. Python environment ────────────────────────────────────────────────────
section "6. Python Environment"
if [ -f "$PROJECT_DIR/.venv/bin/python" ]; then
    ok "Virtual environment exists"
    PYTHON_VERSION=$("$PROJECT_DIR/.venv/bin/python" --version 2>&1 || echo "unknown")
    info "Python:" "$PYTHON_VERSION"
else
    fail "Virtual environment NOT found"
    ERRORS=$((ERRORS + 1))
fi

# ── 7. Configuration ─────────────────────────────────────────────────────────
section "7. Configuration"
if [ -f "$PROJECT_DIR/.env" ]; then
    ok ".env exists"
    # Check required vars without printing secrets
    for var in BOT_TOKEN ADMIN_IDS DATABASE_URL; do
        if grep -q "^${var}=" "$PROJECT_DIR/.env" 2>/dev/null; then
            ok "$var is set"
        else
            warn "$var is not configured"
        fi
    done
else
    fail ".env NOT found — copy .env.example to .env"
    ERRORS=$((ERRORS + 1))
fi

# ── 8. Bot process ───────────────────────────────────────────────────────────
section "8. Bot Process"
TAKHEDROLOGY_PIDS=$(pgrep -f "$PROJECT_DIR/main.py" 2>/dev/null || echo "")
if [ -n "$TAKHEDROLOGY_PIDS" ]; then
    ok "Bot is running (PID: $TAKHEDROLOGY_PIDS)"
else
    info "Bot:" "NOT running"
fi

PIDFILE="/tmp/takhedrology.pid"
if [ -f "$PIDFILE" ]; then
    STALE_PID=$(cat "$PIDFILE" 2>/dev/null || echo "")
    if [ -n "$STALE_PID" ] && kill -0 "$STALE_PID" 2>/dev/null; then
        ok "PID file valid ($STALE_PID)"
    else
        warn "PID file stale (process $STALE_PID not running)"
    fi
else
    info "PID file:" "not present"
fi

# ── 9. Backups ───────────────────────────────────────────────────────────────
section "9. Backups"
BACKUP_DIR="$PROJECT_DIR/backups"
if [ -d "$BACKUP_DIR" ]; then
    BACKUP_COUNT=$(ls -1d "$BACKUP_DIR"/*/ 2>/dev/null | wc -l | tr -d ' ')
    info "Backup count:" "$BACKUP_COUNT"
    LATEST_BACKUP=$(ls -1dt "$BACKUP_DIR"/*/ 2>/dev/null | head -1 || echo "")
    if [ -n "$LATEST_BACKUP" ]; then
        BACKUP_NAME=$(basename "$LATEST_BACKUP")
        ok "Latest backup: $BACKUP_NAME"
    else
        info "Backups:" "directory exists but empty"
    fi
else
    info "Backups:" "no backup directory — run ./project_backup.sh to create one"
fi

# ── 10. Read PROJECT_STATE.md ────────────────────────────────────────────────
section "10. Project State"
if [ -f PROJECT_STATE.md ]; then
    ok "PROJECT_STATE.md found"
    echo ""
    cat PROJECT_STATE.md
else
    warn "PROJECT_STATE.md not found"
fi

# ── Summary ──────────────────────────────────────────────────────────────────
section "Recovery Assessment"
if [ "$ERRORS" -eq 0 ]; then
    ok "Project is READY for development"
else
    fail "Project has $ERRORS issue(s) that need attention"
fi

echo ""
echo "To restore from backup: ./project_recover.sh --restore"
echo "To create a backup:     ./project_backup.sh"
echo "To start the bot:       cd $PROJECT_DIR && bash run.sh"
echo ""
