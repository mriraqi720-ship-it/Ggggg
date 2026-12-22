# AGENTS.md

## Mission

Takhedrology is a professional educational platform for Anesthesia and Critical Care.
Quality, maintainability, and scalability always take priority over speed.

---

## Before Doing Anything

Every new session MUST:

1. Run `./project_status.sh` to inspect the current state.
2. Run `./project_recover.sh` to verify recoverability.
3. Read `PROJECT_STATE.md` for machine-readable context.
4. Read `PROJECT_STATUS.md` completely.
5. Read `ARCHITECTURE.md` completely.
6. Read `CHANGELOG.md`.
7. Inspect the current repository (`git status`, `git log`).
8. Reconstruct the project state.
9. Ask questions if anything is unclear.
10. Never assume.

---

## Non-Negotiable Rules

- Never bypass the architecture.
- Never duplicate business logic.
- Never bypass repositories.
- Never access the database directly from handlers.
- Never create tables using Base.metadata.create_all() in production.
- Alembic is the only schema management system.
- Never add new features while existing workflows are incomplete.
- Prefer refactoring over hacks.
- Every change must preserve scalability.

---

## Development Priority

Always follow this order:

1. Fix bugs.
2. Complete existing workflows.
3. Improve UX.
4. Refactor.
5. Add new features.

Never change this priority.

---

## Admin Panel Rule

The Admin Panel is the project's CMS.

No feature is considered complete unless the Admin Panel can:

- Create
- Edit
- Delete
- Save
- Publish
- Return safely
- Handle errors gracefully

for that feature.

---

## Database Rules

- Every schema change requires an Alembic migration.
- No manual schema modifications.
- No create_all().
- Preserve backward compatibility whenever possible.

---

## Code Quality

Every implementation must be:

- Modular
- Readable
- Documented
- Type hinted
- Async-safe
- Repository → Service → Handler only

---

## Testing

Before considering any task complete:

- Verify imports.
- Verify startup.
- Verify database.
- Verify navigation.
- Verify callbacks.
- Verify ConversationHandlers.
- Verify admin workflow.
- Verify viewer workflow.

Never assume something works because code exists.

---

## Session Recovery

If a session is restarted:

1. Run `./project_status.sh` to inspect current state.
2. Run `./project_recover.sh` to verify recoverability.
3. Read `PROJECT_STATE.md` for machine-readable context.
4. Read `AGENTS.md` (this file).
5. Read `PROJECT_STATUS.md`.
6. Read `ARCHITECTURE.md`.
7. Read `CHANGELOG.md`.
8. Continue exactly where development stopped.

Never restart the project from scratch.

---

## Safety Rules

### Git Operations

- **Never** `git reset --hard` without explicit permission from the user.
- **Never** `git clean -fd` without explicit permission from the user.
- **Never** `git checkout` to another branch without understanding the consequences.
- **Always** check `git status` before any git operation.
- **Always** verify tests pass after changes.

### Database Operations

- **Never** delete or recreate the database without explicit permission.
- **Never** run migrations without understanding the impact.
- **Always** use Alembic for schema changes.
- **Always** backup the database before destructive operations.

### Work Preservation

- **Never** discard uncommitted work.
- **Always** inspect `git status` first.
- **Always** create a checkpoint after a verified feature.
- **Never** claim live verification without actually testing.
- Run `pytest -q` before claiming success.
- Use `./project_status.sh` at the beginning of a new session.
- Use `./project_recover.sh` when recovering a session.
- Create a backup with `./project_backup.sh` before major changes.

---

## Important

When multiple solutions exist:

Choose the solution that produces the cleanest long-term architecture, not the shortest code.

This document is permanent and must be updated whenever the project's development philosophy changes.
