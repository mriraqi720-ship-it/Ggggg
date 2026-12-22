#!/bin/bash
# =============================================================================
# Takhedrology Project Backup — SAFE
# =============================================================================
# Creates a timestamped backup of the project state.
# NEVER modifies the live database or project files.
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

TS=$(date '+%Y-%m-%d_%H%M%S')
BACKUP_BASE="$PROJECT_DIR/backups"
BACKUP_DIR="$BACKUP_BASE/$TS"

echo -e "${BOLD}Takhedrology Project Backup${NC}"
echo "Creating backup: $TS"

# ── 1. Create backup directory ───────────────────────────────────────────────
mkdir -p "$BACKUP_DIR"
ok "Backup directory created: $BACKUP_DIR"

# ── 2. Backup Git state ──────────────────────────────────────────────────────
section "Git State"
if git rev-parse --git-dir >/dev/null 2>&1; then
    BRANCH=$(git rev-parse --abbrev-ref HEAD 2>/dev/null || echo "unknown")
    HEAD_HASH=$(git rev-parse HEAD 2>/dev/null || echo "unknown")
    HEAD_MSG=$(git log -1 --format="%s" 2>/dev/null || echo "unknown")
    DIRTY=$(git status --porcelain 2>/dev/null | wc -l | tr -d ' ')

    git log -1 --format="%H" > "$BACKUP_DIR/git_checkpoint.txt"
    git diff > "$BACKUP_DIR/uncommitted.patch" 2>/dev/null || true
    git diff --cached > "$BACKUP_DIR/staged.patch" 2>/dev/null || true

    ok "Git state captured"
    info "Branch:" "$BRANCH"
    info "HEAD:" "$HEAD_HASH — $HEAD_MSG"
    info "Uncommitted changes:" "$DIRTY files"
else
    warn "Not a Git repository — skipping git backup"
fi

# ── 3. Backup source code ────────────────────────────────────────────────────
section "Source Code"
tar -czf "$BACKUP_DIR/project.tar.gz" \
    --exclude='.venv' \
    --exclude='__pycache__' \
    --exclude='.mypy_cache' \
    --exclude='.pytest_cache' \
    --exclude='.ruff_cache' \
    --exclude='*.log' \
    --exclude='.coverage' \
    --exclude='.coverage.*' \
    --exclude='data/*.db' \
    --exclude='data/uploads' \
    --exclude='logs' \
    --exclude='backups' \
    --exclude='.env' \
    --exclude='bot.log' \
    --exclude='bot_*.log' \
    --exclude='test_restart.log' \
    --exclude='print_token.py' \
    --exclude='test_import_main.py' \
    --exclude='run.sh.broken' \
    . 2>/dev/null

BACKUP_SIZE=$(du -sh "$BACKUP_DIR/project.tar.gz" | cut -f1)
ok "Source code archived ($BACKUP_SIZE)"

# ── 4. Backup database ───────────────────────────────────────────────────────
section "Database"
DB_PATH="$PROJECT_DIR/data/takhedrology.db"
if [ -f "$DB_PATH" ]; then
    # Use sqlite3 .backup for safe backup (works even with WAL)
    timeout 30 sqlite3 "$DB_PATH" ".backup '$BACKUP_DIR/takhedrology.db'" 2>/dev/null || \
        cp "$DB_PATH" "$BACKUP_DIR/takhedrology.db"
    DB_SIZE=$(du -sh "$BACKUP_DIR/takhedrology.db" | cut -f1)
    ok "Database backed up ($DB_SIZE)"

    # Also backup WAL if present
    if [ -f "$DB_PATH-wal" ]; then
        cp "$DB_PATH-wal" "$BACKUP_DIR/takhedrology.db-wal" 2>/dev/null || true
        ok "WAL file backed up"
    fi
else
    warn "Database not found — skipping"
fi

# ── 5. Backup migrations ─────────────────────────────────────────────────────
section "Migrations"
if [ -d "$PROJECT_DIR/migrations" ]; then
    cp -r "$PROJECT_DIR/migrations" "$BACKUP_DIR/migrations"
    ok "Migrations backed up"
fi

# ── 6. Copy documentation ────────────────────────────────────────────────────
section "Documentation"
for doc in PROJECT_STATUS.md PROJECT_STATE.md PROJECT_RECOVERY.md ARCHITECTURE.md CHANGELOG.md AGENTS.md README.md .env.example; do
    if [ -f "$PROJECT_DIR/$doc" ]; then
        cp "$PROJECT_DIR/$doc" "$BACKUP_DIR/"
    fi
done
ok "Documentation copied"

# ── 7. Write metadata ────────────────────────────────────────────────────────
section "Metadata"
cat > "$BACKUP_DIR/metadata.txt" << EOF
Takhedrology Backup
===================
Timestamp: $TS
Created: $(date '+%Y-%m-%d %H:%M:%S %Z')

Git State:
  Branch: ${BRANCH:-unknown}
  Checkpoint: ${HEAD_HASH:-unknown}
  Message: ${HEAD_MSG:-unknown}
  Uncommitted files: ${DIRTY:-unknown}

Database:
  Path: data/takhedrology.db
  Size: ${DB_SIZE:-unknown}

Contents:
  project.tar.gz   - Source code (excludes .venv, __pycache__, .env, logs)
  takhedrology.db  - SQLite database (safe copy)
  migrations/      - Alembic migration files
  *.md             - Project documentation
  *.patch          - Uncommitted changes (if any)
  git_checkpoint.txt - Git HEAD at backup time
  metadata.txt     - This file
EOF
ok "Metadata written"

# ── 8. Create restore script ─────────────────────────────────────────────────
cat > "$BACKUP_DIR/RESTORE.sh" << 'RESTORE_EOF'
#!/bin/bash
echo "This backup can be restored with:"
echo "  ./project_recover.sh --restore"
echo ""
RESTORE_EOF
chmod +x "$BACKUP_DIR/RESTORE.sh"

# ── Summary ──────────────────────────────────────────────────────────────────
TOTAL_SIZE=$(du -sh "$BACKUP_DIR" | cut -f1)
section "Backup Complete"
info "Location:" "$BACKUP_DIR"
info "Total size:" "$TOTAL_SIZE"
info "Contents:"
echo "    project.tar.gz  — source code"
echo "    takhedrology.db — database"
echo "    migrations/     — alembic"
echo "    *.md            — documentation"
echo "    metadata.txt    — backup info"
echo "    RESTORE.sh      — quick restore helper"
echo ""
echo "To restore: ./project_recover.sh --restore"
echo ""
