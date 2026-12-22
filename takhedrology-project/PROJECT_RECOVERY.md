# Takhedrology — Project Recovery Guide

## Quick Start (New Session)

When starting a new OpenCode/Laguma session, tell the agent:

```
Recover Takhedrology and continue from the latest verified checkpoint.
Project: /tmp/opencode/takhedrology
```

The agent should then:

1. Run `./project_status.sh` to inspect the current state
2. Run `./project_recover.sh` to verify recoverability
3. Read `PROJECT_STATE.md` for machine-readable context
4. Read `AGENTS.md` for development rules
5. Read `PROJECT_STATUS.md` for full project context
6. Continue from the current priorities

---

## Canonical Project Location

```
/tmp/opencode/takhedrology
```

This is the ONLY active copy. Do not create duplicates.

---

## How to Identify the Latest Verified Commit

```bash
grep 'latest_verified_checkpoint' PROJECT_STATE.md
```

Or:

```bash
git log --oneline -10
```

The verified checkpoint is documented in `PROJECT_STATE.md` and was created by the recovery system.

---

## How to Inspect Git Changes

```bash
# Full status
git status

# Diff of uncommitted changes
git diff

# List untracked files
git ls-files --others --exclude-standard

# Recent commits
git log --oneline -10
```

---

## How to Check Database

```bash
# Read-only status (never modifies database)
./project_status.sh

# Quick check
sqlite3 data/takhedrology.db "SELECT COUNT(*) FROM topics;"
sqlite3 data/takhedrology.db "SELECT version_num FROM alembic_version;"
```

---

## How to Check Backups

```bash
# List all backups
ls -la backups/

# Check latest backup metadata
cat backups/$(ls -1t backups/ | head -1)/metadata.txt
```

---

## How to Restore Safely

**NEVER restore without a safety backup first.**

```bash
# This creates a safety backup of current state, then restores
./project_recover.sh --restore
```

The restore process:
1. Shows what will be overwritten
2. Requires typing `RESTORE` to confirm
3. Creates a safety backup of the current state
4. Restores source code, database, and git state from the latest backup

---

## How to Start the Bot

```bash
cd /tmp/opencode/takhedrology
bash run.sh
```

The `run.sh` script:
- Kills any existing instances
- Uses PID file to prevent duplicates
- Auto-restarts with exponential backoff on crash
- Logs to `bot.log`

---

## How to Stop Only Takhedrology Processes

```bash
# Find Takhedrology processes
pgrep -fa "main.py" | grep takhedrology

# Graceful stop
kill <PID>

# Force stop (if needed)
kill -9 <PID>

# Clean up stale PID file
rm -f /tmp/takhedrology.pid
```

**DO NOT** blindly kill all Python processes — other processes may be running.

---

## How to Verify Telegram Polling

```bash
# Check bot logs for polling activity
tail -20 bot.log

# Look for these messages:
# "Polling updates from Telegram started"
# "getUpdates finished with return value"
# "No new updates found"
```

---

## How to Avoid Duplicate Bot Instances

1. The `run.sh` script uses a PID file (`/tmp/takhedrology.pid`)
2. Before starting, check for running instances:
   ```bash
   pgrep -fa "main.py" | grep takhedrology
   ```
3. If a stale PID file exists, remove it:
   ```bash
   rm -f /tmp/takhedrology.pid
   ```
4. Never start a second instance without stopping the first

---

## Creating a Checkpoint

After verifying a feature works (tests pass, bot starts):

```bash
git add -A
git commit -m "checkpoint: <description of what was completed>"
```

Update `PROJECT_STATE.md` with the new checkpoint hash.

---

## Backup Schedule

Create backups:
- Before major changes
- After verified features
- At the end of each session
- When explicitly requested

```bash
./project_backup.sh
```

---

## Safety Rules

- **Never** `git reset --hard` without explicit permission
- **Never** `git clean -fd` without explicit permission
- **Never** delete the database without explicit permission
- **Never** run `rm -rf` on project directories
- **Always** create a backup before destructive operations
- **Always** check `git status` before any git operation
- **Always** verify tests pass after changes
