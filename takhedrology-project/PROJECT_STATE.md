# PROJECT_STATE.md — Machine-Readable Project State
# This file is read by recovery scripts and coding agents.
# Keep it concise. Update after every verified checkpoint.

canonical_path: /tmp/opencode/takhedrology
current_branch: main
latest_verified_checkpoint: c8120dd
checkpoint_message: "Topic content always routes through internal Pages; Edit Topic opens first page (871 tests, 2026-09-16)"
checkpoint_date: 2026-09-16
head_commit: c8120dd
head_message: "Route all Topic content through internal Pages; Edit Topic opens first page"

current_phase: "Recovered checkpoint 5efa60c (docs HEAD 6779289); carried forward the uncommitted Pages-routing WIP, verified full suite 871/871 green, committed as c8120dd. New Topic bodies store [Page 1]; Edit Topic on a page-backed topic opens the first page. DB stamped m00000000001 (head)."

completed_features:
  - User registration and role management
  - Main menu navigation with module selection
  - Topic browsing by module
  - Topic viewer with dynamic sections
  - Multi-strategy search (exact, prefix, partial, fuzzy)
  - Admin panel with categorized menu and navigation stack
  - Topic editor with section-based editing
  - Media management (upload, list, preview, reorder, cover, delete)
  - References management
  - MCQ management
  - Drug detail editing
  - MCQ quiz with score tracking
  - Settings with language switching (EN/AR)
  - Dynamic module section registry
  - Entity-aware content storage (bold/underline/blockquote)
  - Excel drug import (end-to-end with dry-run)
  - Admin edit-from-reading-view
  - Drug card short description editor
  - Pydantic → dataclass migration
  - Topic deletion with cascading dependent records
  - Production run.sh with process lifecycle management
  - Medical calculators module (9 calculators, EN/AR, clinical interpretations, responsive keyboard)
  - Acid–Base Balance dedicated presenter v2: natural-sentence format, no arrows/numbered items/الخالصة; dynamic clinical logic preserved
  - Section media: image-to-section assignment via existing Media Library
- Section albums: multiple images render as native Telegram MediaGroup (no synthetic pagination)
- Drugs presentation Phase 1: Description removed from display/edit/share; general_info inline as Drug Information; nav labels unbracketed, section titles bracketed
- Media Telegram file_id persistence: uploads persist file_id; all image surfaces (proto cover, proto section images, viewer cover, viewer media) prefer file_id with local-file fallback
- Airway CMS: DB-driven sections/topics (airway_sections/airway_topics/airway_media/airway_references), Add/Manage Section & Topic, Rich Text content, Draft/Published, SWAP reorder, refs shown separately
- Gallery system: centralized admin media management (Add Image / Manage Gallery), section→topic→images, derived from existing authoritative content structure
- Admin Panel redesign: CONTENT / MEDICAL CALCULATORS / TESTS / GALLERY / USERS / SEARCH, data-driven content sections, SWAP reordering
- Global Rich Text / content formatting system (src/utils/content.py) — one content pipeline reused by every content type
- Strict Section → Subsection → Topic hierarchy enforced across the generic content tree (topics only under subsections, subsections only under sections)
- Temporary Legacy Topics admin migration area: lists unmoved topics, Section→Subsection move preserves content/media/references
- Gallery system hierarchy fix: images attach Section→Subsection→Topic→Gallery only (strict depth enforcement, subtree price anchoring)
- Multi-page internal Topic pages: Topics stay leaves; **[Page 1]..[Page N] 1-based** internal subdivision with one shared gallery + one shared reference set; viewer next/prev page-flip + jump-to-page menu + admin-only ✏️ *Edit Page* button on each page screen; admin add/edit/toggle/delete/SWAP-reorder + seed **[Page 1]** from topic text; backward-compatible (topics without pages render exactly as before); topic texts wrapping in the legacy single-screen view get an admin-only ✏️ *Edit Topic* button on the viewer
- Publish-on-first-content: new Topics stay Draft during creation (never exposed empty); auto-publish once real content is saved — single-page (body prompt) and multi-page (first page added to a content-less topic); explicit Draft via the manual publish toggle is never overridden; existing Topics untouched
- Topic content always routes through internal Pages: a new Topic's first body is stored as internal **[Page 1]** (`create_page`) instead of the legacy `rich_text` column, then auto-published; admin Edit Topic opens the first page's `EDIT_PAGE_TEXT` flow whenever the topic already has pages (shared `_start_page_text_edit()` helper with the per-page editor); topics without pages keep the legacy single-screen `rich_text` edit

important_constraints:
  - Repository → Service → Handler architecture (never bypass)
  - i18n system for all UI strings (never hardcode)
  - Medical terminology never literally translated
  - Section-driven editing from module_sections.py
  - Alembic is the only schema management system
  - No AI integration until explicitly requested

test_result: "871/871 passed (2026-09-16): checkpoint 5efa60c + Pages-routing WIP carried forward and verified in one green suite"
database_location: data/takhedrology.db
database_exists: true
alembic_stamp: m00000000001 (head)

work_in_progress:
  task: "Recovered 5efa60c, verified and committed the Pages-routing WIP as c8120dd; suite 871/871 green. Continue from Current Priorities in PROJECT_STATUS.md."
  code_state: "HEAD c8120dd == latest verified checkpoint; working tree clean; DB stamped m00000000001 (head). Full suite 871 passed (2026-09-16)."
  pending:
    - "Migrate any remaining legacy topics in live DB via the admin Legacy Topics area"
    - "Continue from Current Priorities in PROJECT_STATUS.md"

environment_note: |
  Termux + proot-distro on Android. Do NOT pipe long-running python/pytest
  output through tail/head — pytest+pipe deadlocks under PRoot. Run commands
  with direct stdout and generous timeouts.

recovery_instructions: |
  1. Run ./project_status.sh
  2. Read PROJECT_STATE.md
  3. Read AGENTS.md
  4. Read PROJECT_STATUS.md
  5. Continue from Current Priorities in PROJECT_STATUS.md

how_to_start_bot: "cd /tmp/opencode/takhedrology && bash run.sh"
how_to_stop_bot: "kill $(pgrep -f 'main.py' | grep -v $$)"
how_to_backup: "./project_backup.sh"
how_to_restore: "./project_recover.sh --restore"
