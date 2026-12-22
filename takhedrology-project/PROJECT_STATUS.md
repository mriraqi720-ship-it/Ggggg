# Takhedrology

## Project Vision

Takhedrology is a professional educational platform for Anesthesia and Critical Care students. Built on Telegram, it provides comprehensive learning resources including drug databases, airway management techniques, ventilator settings, clinical protocols, lectures, medical calculators, MCQ examinations, and AI-assisted learning. This is not just a Telegram bot — it is a scalable medical education system designed for reliability, multilingual support, and professional content management.

## Core Principles

- **Clean Architecture**: Strict separation of concerns across layers (handlers → services → repositories → models)
- **Repository → Service → Handler pattern**: Each layer has a single responsibility. Handlers handle Telegram interactions, services contain business logic, repositories handle data access.
- **Async SQLAlchemy**: All database operations use async/await with aiosqlite for non-blocking I/O
- **Multilingual support**: Full i18n system with English and Arabic, using JSON locale files and a `Keys` enum for type-safe translation lookups
- **No duplicated business logic**: Business logic lives exclusively in services. Handlers and repositories never contain business rules.
- **Scalability first**: Modular design allows adding new content types without schema changes to core tables. Reference tables replace ENUMs for zero-migration extensibility.
- **Section-driven editing**: The Topic Editor and Topic Viewer both load sections dynamically from `module_sections.py`. Adding a new module or section requires zero handler changes.

## Translation Rules

- UI is translated using JSON locale files (`src/i18n/locales/en.json` and `ar.json`)
- Medical terminology must NEVER be translated literally
- Terms such as:
  - Propofol, Ketamine, Succinylcholine
  - Mallampati, Direct Laryngoscopy
  - Macintosh, Miller
  - ASA, RSI, DL, VL
  remain in their internationally accepted form
- Only surrounding explanatory text is translated
- The `Keys` class in `src/i18n/keys.py` provides type-safe translation keys (221 keys)

## Current Architecture

### Implemented Layers

| Layer | Package | Status | Description |
|-------|---------|--------|-------------|
| Entry Point | `main.py` | Complete | Bot initialization, handler registration, startup/shutdown lifecycle |
| Configuration | `src/config/` | Complete | Settings (pydantic-settings), module section registry (`module_sections.py`) |
| Core | `src/core/database/` | Complete | Async engine, session factory, BaseModel, seed data (10 reference tables) |
| Models | `src/models/` | Complete | 31 SQLAlchemy ORM models (25 ORM classes + 6 junction tables) |
| Schemas | `src/schemas/` | Partial | Pydantic schemas for users (`UserCreate`, `UserResponse`) and search (`SearchResult`) |
| Repositories | `src/repositories/` | Complete | 10 repositories (user, admin, search, topic, topic_section, media, reference, mcq, drug_detail, quiz_progress) |
| Services | `src/services/` | Complete | 8 services (user, admin, search, topic, topic_editor, media, reference, mcq) |
| Handlers | `src/handlers/` | Complete | 7 handlers (start, module, viewer, search, admin, editor, settings) + main.py inline `back_to_menu_callback` |
| Keyboards | `src/keyboards/` | Complete | 6 keyboard builders (main_menu, admin, editor, search, settings, module) |
| States | `src/states/` | Complete | 3 ConversationHandler state enums (admin: 19 states, editor: 26 states, search: 3 states) |
| i18n | `src/i18n/` | Complete | Translation service, loader, keys enum (221 keys), 2 locales (en, ar) |
| Utilities | `src/utils/` | Complete | Logging setup, slug generation |

### Scaffolded but Empty

| Package | Description |
|---------|-------------|
| `src/modules/` | 11 feature modules scaffolded (admin, ai_assistant, airway, calculators, drugs, exams, lectures, mcq, protocols, users, ventilator) — directory structures exist but contain only empty `__init__.py` files |
| `src/middlewares/` | Empty placeholder (only `__init__.py`) |
| `tests/` | Contains `test_functional.py` only — no unit or integration tests |

### Database

- **Engine**: SQLAlchemy 2.0 async with aiosqlite (SQLite)
- **URL**: Configurable via `DATABASE_URL` env var (default: `sqlite+aiosqlite:///data/takhedrology.db`)
- **Tables**: 31 tables across reference (10), core (4), module-specific (6), content (5), junction (6)
- **Migrations**: Alembic configured; 2 migrations (initial schema creating all 31 tables + no-op migration preserving original change history)
- **Seed Data**: 10 reference tables auto-seeded on startup (idempotent)

### Key Features Working

- **User registration and role management**: `/start` command creates or retrieves users, syncs admin role from `ADMIN_IDS` config
- **Main menu navigation**: Module selection buttons with icons for all content modules
- **Topic browsing by module**: Lists published topics per module with title and description
- **Topic viewer with dynamic sections**: Loads sections from `module_sections.py`, displays only non-empty sections, supports cover images
- **Multi-strategy search**: Exact match, prefix, partial (LIKE), fuzzy (SequenceMatcher) with mock data fallback
- **Admin panel**: Dashboard with stats (modules, topics, published, draft, media, MCQs, references, users), content browsing by module, paginated topic lists with filters, topic detail view
- **Topic editor (section-based)**: Dynamic section loading per module, section editing with upsert, completion percentage with progress bar, publish validation (required sections), delete with confirmation, preview mode
- **Media management**: Upload from Telegram (photo/video/document/audio), list/preview/reorder/set cover/remove from topic/permanent delete with usage warnings
- **References management**: Add/list/delete scientific references per topic with citation formatting
- **MCQ management**: Add/list/delete MCQ questions per topic with linked questions
- **Drug detail editing**: Module-specific drug detail form (generic name, trade names, drug class, route, pregnancy category, controlled drug schedule)
- **MCQ quiz (viewer)**: Shuffle questions, answer feedback, score tracking, progress recording via `QuizProgressRepository`
- **Settings with language switching**: EN/AR toggle persisted to database
- **Dynamic module section registry**: `module_sections.py` defines sections per module with weights, required flags, and completion calculation

### Known Issues

- **No `MissingGreenlet` in recent logs**: The previously reported lazy-load error may have been resolved, but could recur with unoptimized queries.

## Resolved Issues

The following issues were identified during manual testing and fixed:

1. **Bookmarks & Profile buttons unresponsive** — callback_data missing `module:` prefix
2. **Add Topic showing 14 modules** — Now filtered to only the 6 modules in `MODULE_SECTIONS`
3. **Publish not moving topics to published list** — `status_id` was not being updated to 3
4. **Edit Topics showing "Coming Soon"** — Routed directly to the existing Topic Editor
5. **Admin topic search showing "Coming Soon"** — Wired to existing `AdminService.search_topics()` with a ConversationHandler flow

## Non-Negotiable Design Decisions

These architectural decisions are permanent. They must never change without explicit approval.

- **Repository → Service → Handler architecture** — All data access goes through repositories. All business logic lives in services. Handlers only handle Telegram interactions.
- **UI translations are stored only in locale JSON files** — Never hardcode user-facing strings in Python code. All strings go through `src/i18n/locales/` and the `Keys` enum.
- **Medical terminology is never literally translated** — Drug names, procedure names, and internationally recognized terms remain in their accepted English form across all languages.
- **Educational content is stored in the database** — All topic content, sections, and module-specific data live in SQLite via SQLAlchemy. No content is hardcoded in source files.
- **AI-generated content is a future feature only** — No AI integration exists or will exist until explicitly requested and designed.
- **Media is stored separately from topic text** — Media assets (images, videos, documents) are managed through the `media` table and junction tables, never embedded in topic text fields.
- **Every feature must support multilingual UI** — Any new handler, keyboard, or user-facing component must use the i18n system. No exceptions.
- **Section-driven editing** — The editor and viewer both load their section definitions from `module_sections.py`. No handler or keyboard hardcodes module-specific sections.

## Current Priorities

Ordered by development priority. Work should proceed top-to-bottom.

1. ~~**Fix duplicate polling conflict**~~ — ✅ RESOLVED: PID file lock added to `run.sh` prevents multiple instances.
2. **Populate feature modules** — Implement drugs, airway, ventilator, and protocols modules with real content and module-specific handlers.
3. **Content versioning workflow** — Implement topic revision creation, rollback, and audit trail using the existing `topic_revisions` table.
4. **Publishing workflow** — ~~Publish action now correctly sets `status_id` and `published_at`~~. Draft → review → archive state machine with proper permissions still needed.
5. **MCQ exam module** — Build standalone exam sessions (beyond per-topic quizzes), question bank, scoring, and results review.
6. **Calculator module** — Implement medical calculators with formula evaluation and input validation.
7. **User progress tracking** — Add progress tables and features for tracking learning completion.
8. **Media upload and management improvements** — Add bulk upload, admin media library view, and media reuse across topics.

## Deferred Features

These features are intentionally postponed. They must not be implemented unless explicitly requested.

- **AI assistant** — AI-powered learning support. Not designed or scoped yet.
- **OCR** — Optical character recognition for medical images. No use case defined.
- **Voice search** — Speech-to-text search functionality. Not prioritized.
- **Automatic content import** — Bulk import from external medical databases. Not scoped.
- **Drug interaction engine** — Cross-drug interaction checking. Requires dedicated data model design.
- **Discussion forums** — User-generated discussions on topics. Not scoped.
- **Live sessions** — Real-time educational sessions. Not scoped.
- **Certificate system** — Course completion certificates. Not scoped.

## Known Technical Debt

Items that need attention but are not blocking current development.

- **Mock search fallback** — `SearchService` falls back to 40+ hardcoded mock items when the database is empty. This should be removed once real content is seeded.
- **Empty module packages** — 11 modules under `src/modules/` are scaffolded but empty. The directory structure exists but contains only empty `__init__.py` files.
- **Placeholder handlers** — Some module callbacks in `src/handlers/module.py` show placeholder messages instead of real content (calculators, mcq, bookmarks, profile).
- **No test coverage** — Only `tests/test_functional.py` exists. No unit tests, no integration tests, no pytest configuration for running tests.
- **Incomplete schemas** — Only `user` (UserCreate, UserResponse) and `search` (SearchResult) Pydantic schemas exist. Other entities lack validation schemas.
- **`middlewares/`** — Empty package. No middleware is implemented.
- **`tests/`** — Only `test_functional.py` exists. No unit or integration test files.
- **Inline `back_to_menu_callback`** — The main menu return handler is defined in `main.py` rather than in a dedicated handler module.

## Session Startup Instructions

At the beginning of every new OpenCode session:

1. Read `PROJECT_STATUS.md` and `ARCHITECTURE.md`.
2. Summarize the current state of the project (layers, features, known issues).
3. Verify the current project state:
   - Check `bot.log` for recent errors (last 50 lines).
   - Run `git status` if in a git repo.
   - Check for any uncommitted changes.
4. Continue only from the current priorities listed in `## Current Priorities`.
5. Never redesign existing architecture unless explicitly requested.
6. Before writing code, verify which layer the change belongs to (handler/service/repository/model).

## Session Shutdown Checklist

Before ending a session:

- Update `PROJECT_STATUS.md` with completed milestones (mark items as done in Current Priorities, move to a Completed section if appropriate).
- Update `CHANGELOG.md` with a summary of changes made.
- List remaining work and any new technical debt discovered.
- Ensure no secrets or credentials are committed.
- Run linter (`ruff check src/`) if code was modified.
- Verify bot can still start without import errors (`python -c "from main import create_bot"`).
