# Changelog

All notable changes to the Takhedrology project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [Unreleased]

### Fixed
- Content Tree back navigation from the legacy single-screen topic view: opening a topic that has no internal pages now records its parent section in `user_data["tree_view_topic_parent"]` (mirroring what the multi-page path already does), so the Back button re-renders the topic's section children instead of falling through to the parent stack. `tests/test_airway_cms.py::test_back_navigation_remembers_section` passes (871 tests)

### Changed
- **Topic content always routes through internal Pages**: saving a new Topic's first body (creation prompt, `ADD_TOPIC_RICH_TEXT`) now stores the content as internal **[Page 1]** via `create_page()` — no longer writing to the legacy `rich_text` column — then auto-publishes the topic
- **Admin "Edit Topic" opens the first page** when the topic already has pages: `tree_admin_edit_start` now enters the `EDIT_PAGE_TEXT` flow for the first page via a shared `_start_page_text_edit()` helper (also used by the per-page editor `treeadmin.page.edit`), so page-backed topics are always edited as pages; topics with no pages keep the legacy single-screen `rich_text` edit
- `tests/test_airway_rich_text.py::test_handler_capture_encodes_entities` now asserts the captured content lands in the topic's first Page instead of the node's `rich_text` column
- **1-based page numbering in the Content Tree**: page labels are now `[Page 1]`, `[Page 2]`, … everywhere the user or admin sees them (viewer page header, Previous/Next, jump menu, admin Pages menu, SWAP/reorder list). `display_order` stays 0-based internally — only the display is 1-based (matching how humans count pages)
- **Direct page / topic editing from the viewer** (admins/editors only): the page-view screen now carries a ✏️ *Edit Page* button that jumps straight into the edit flow for the page currently shown (no detour through the Admin menu), and topics that still render in the legacy single-screen view get an admin-only ✏️ *Edit Topic* button on the viewer itself. Normal users continue to see only the plain page navigation — no edit controls are render or routed for them (admin detection happens per-view, `auth_service.is_admin`)
- Sanitized the seed prompt wording: reusing a topic's text now creates **[Page 1]** (was `[Page 0]`) in both `en` and `ar`

### Added
- i18n `tree.user.page_edit` / `tree.user.topic_edit` (`en.json`, `ar.json`, `keys.py`)
- 3 new tests: an admin sees an edit control for the currently-shown page on the viewer (page 1 and after Next), a normal user sees no page edit controls, and an admin sees the Edit Topic button on a legacy topic while a normal user does not

- **Publish-on-first-content for Content Tree Topics**: a new Topic stays Draft during creation (never exposed empty); as soon as real content is saved it auto-publishes
  - Single-page: saving the topic body via the creation prompt flips the topic to Published (cancelling the body leaves it Draft)
  - Multi-page: adding the first page to a content-less topic publishes it (seed/add-page on a topic that already has content is untouched)
  - Explicit Draft choices made via the manual publish toggle are never overridden — adding more content to an explicitly drafted topic keeps it Draft
  - New `ContentTreeService.publish_topic()` (idempotent, no-op if missing/not-a-topic/already published)
  - Existing Topics and data are not migrated; the manual `treeadmin.publish:<id>` toggle remains the explicit control
  - 4 new tests in `tests/test_content_pages.py`

### Added
- **Multi-page internal Topic pages** (`content_node_pages` table, migration `m00000000001`): a Topic stays a single leaf in the Content Tree (Section → Subsection → Topic); Pages are a zero-based internal subdivision `[Page 0]`, `[Page 1]`, … shown only to users, never a tree level
  - One shared gallery and one shared reference set per Topic — all pages use them (`part_id` intentionally not added to media or references)
  - Viewer: opening a Topic with pages lands on `[Page 0]`; Next/Previous page-flip replaces the message in place; "📑 Pages (N)" jump-to-page menu; Back returns to the section listing
  - Admin: Pages + Add Page buttons on the topic node screen; Add Page asks for the new page's text only (no auto-split); seed `[Page 0]` from existing topic text when a topic has no pages yet (yes/no); edit page text; toggle active; delete with matching-confirm guard; SWAP reorder within the existing reorder engine (`tree_page` kind, labels `[Page i]`)
  - Backward compatible: a Topic with no active pages renders exactly as before (title + `rich_text`)
  - `content_node_pages` deletion cascaded in `ContentNodeRepository.delete_node` for both container-subtree and topic branches; `passive_deletes=True` on the `pages` relationship
  - 17 new tests in `tests/test_content_pages.py` (model/repo/service, viewer paging + boundaries + inactive-hidden + jump menu + shared refs, admin seed/add/edit/toggle/delete-confirm, `tree_page` SWAP)

### Changed
- Gallery hierarchy fix: images attach strictly at Section → Subsection → Topic → Gallery (depth enforcement), subtree price anchoring preserved
- `main.py` now registers `tree.page.{view,next,prev,menu}` and `treeadmin.pages` / `treeadmin.page.{seed,add,edit,toggle,del,del.confirm}` callbacks
- `src/states/tree.py`: `ADD_PAGE_TEXT = 14`, `EDIT_PAGE_TEXT = 15`
- i18n: new admin + user page keys in `keys.py`, `en.json`, `ar.json`
- Live database upgraded `l00000000001` → `m00000000001` (Alembic)

### Fixed
- `ContentNodeRepository.delete_node` no longer fails with `NOT NULL constraint failed: content_node_pages.content_node_id` — pages rows are explicitly deleted with references/media before the node is removed (SQLite FK cascade not relied upon)
- Bot startup crash (`NameError: tree_page_view_callback`) — page callbacks were registered in `main.py` but missing from the content_tree import list

### Added
- **Strict Section → Subsection → Topic hierarchy** for the generic content tree: topics can only be created inside subsections, subsections only inside sections; Add Topic parent picker lists subsections only; a bad parent is rejected with an i18n notice and no row is created; admin children list shows depth-aware Add Subsection / Add Topic buttons
- **Temporary Legacy Topics admin migration area** (`src/handlers/legacy_topics.py`): lists a module's topics not yet under a subsection; lets an admin move a topic Section → Subsection while preserving title, rich text, media, references, flags and ordering; admin-guarded; already-moved topics are never re-touched; reachable from the Content Tree admin panel ("Legacy Topics" button). Intended for removal once migration is complete.
- `ContentNodeRepository.get_subsections()` helper
- 9 new tests (6 legacy migration + 3 strict-hierarchy) in `tests/test_legacy_topics.py` and `tests/test_admin_panel_redesign.py`; suite grown to 842

### Changed
- Legacy hierarchy regressions updated: reorder/add-topic tests now operate against subsections
- Session recovery: DB verified (38 tables, alembic stamp `l00000000001` head); PROJECT_STATE.md refreshed (842/842 tests, checkpoint c66992e)

### Fixed
- `get_tree_admin_nodes_keyboard` now receives the parent type and renders depth-correct add buttons (was offering both Add Subsection and Add Topic at every level)

### Added
- **Acid–Base full analysis pipeline** (v2 — canonical natural-sentence format): no arrows →, no numbered results (1. 2. 3.), no الخلاصة section, no acute/chronic comparison blocks in user output; natural sentences with "بالmarginTop" verdicts; primary disorder step reports ONLY the primary finding; compensation uses `measured_within/above/below` combined sentences; AG section: separate value/reference/verdict lines; Delta AG: separate lines with "بالmarginTop"; Mixed Acid–Base Disorder header with bullet-point results
- **ETT dedicated presenter**: أولاً — ETT ID (Uncuffed/Cuffed sub-lines) · ثانياً — Depth to teeths; adult branch keeps its established ranges (7.0–8.0 / 6.5–7.5 / 18–22); الملاحظات المرجعية section with the child formulas note
- Maintenance Fluid المعادلة reference section (4-2-1: أول 10 kg / ثاني 10 kg / الوزن المتبقي) via DB heading override

### Changed
- Fluid Deficit reference wording finalized exactly as specified (في الأولى، no trailing bullet/period on second line)
- Acid–Base case-data rows use قيمة-prefixed labels; AB section renamed النتيجة النهائية
- ETT/Maintenance references restored through the standard DB/locale/definition fallback chain; seed override map extended (المعادلة، الملاحظات المرجعية headings)
- Test suite grown to 623; FinalSpecV2 contract class covers the full §14 matrix (infant/cuffed, IBW sexes, AB ±NaCl, compensated/mixed, RTL line-structure)

### Fixed
- ETT infant branch presentation (was a single crammed bullet; now the step layout, verified end-to-end from form flow to render)
- Summary section vanished whenever pH was severe-red (indentation bug appended only in the orange branch)

- **Final calculator UI specification implemented for all 9 calculators**: bold Arabic input labels, bold+underlined validation messages (including numeric-prompt error replies), formula lines as `• المعادلة/Formula:` bullets with bold+underline text, English titles everywhere, per-calculator section layouts
- **Acid–Base dedicated presenter** (`بيانات الحالة → التحليل → النتيجة → الخلاصة`): step-by-step analysis with existing thresholds; primary disorder resolved by pH side of the 7.4 midpoint inside the normal band (per source-material reasoning); absolute PaCO₂ bands (35–45) classify the respiratory disorder while Winter ±2 judges only compensation appropriateness; associated-disorder suppression when compensation is appropriate; optional AG step when Na⁺/Cl⁻ supplied
- Blood Loss Replacement renders two labeled rows (`التعويض (بCrystalloids)` / `التعويض (بAlbumin 5%)`); Fluid Deficit renders العجز الكلي + تعويض الساعة 1–3 rows — both via the structured-results path (`results_exclusive`)
- Seed override map (`_ROW_OVERRIDES`) for DB-driven presentation upgrades (Blood Loss results heading `الحسابات/Calculations`); seed refreshed against the live database (108 rows)

### Changed
- ETT / Pediatric Weight / Maintenance Fluid / Blood Loss: Clinical Assessment and/or References removed via definition-level flags; Fluid Deficit keeps References with the exact specified notes; IBW keeps assessment, drops references
- Exact Arabic reference notes for Fluid Deficit and Blood Loss Replacement stored in locales and seeded DB rows verbatim (incl. original spelling "Crytsalloids")
- `calc.names` Arabic overrides removed except structural parallelism entry — titles stay English in both locales; MAP/IBW result labels abbreviated to MAP/IBW
- Acid–Base stale shared-renderer tests rewritten for the dedicated presenter; 22 stale assertions updated to the new spec; new TestFinalUIFormatting class (12 contracts incl. seeded-DB heading end-to-end)
- Test suite grown to 613 (was 582 at session start)

### Fixed
- AB compensation line reused HCO₃-range wording when no metabolic disorder exists ("لا يوجد اضطراب أيضي مصاحب" now shown)

### Removed
- Acid–Base references section (per final spec structure); Delta AG / Corrected HCO₃⁻ duplicate metric rows from its page

- **Optional calculator inputs**: `CalculatorInput.optional` flag — Acid-Base Na/Cl are now optional, so the calculator works from blood gas values alone (AG analysis degrades gracefully: primary row falls back to HCO₃, AG-derived extras and diagnosis branches skip cleanly)
- "(optional)" marker on acid-base form fields and form buttons (i18n `calc.input_optional`, EN/AR)
- **Renderer annotations**: admin-authored section annotations (`CalculatorContentService.get_annotation`) now append after the dynamic Case Data / Results / Assessment rows; absent annotations leave output byte-identical
- Definition-level presentation flags on `CalculatorDef` (`show_assessment`, `show_references`, …): UI-only gates layered under the admin DB visibility controls
- 18 new tests covering optional inputs, annotation wiring and presentation flags

### Fixed
- `_calculate_acid_base()` crashed with KeyError when Na/Cl were absent (the WIP had made metrics/extras/validate None-safe but missed the primary calculator)
- `_acid_base_assessment()` dereferenced `ag > 12` when AG was unavailable; HCO₃-only classification now runs when Na/Cl are not provided
- Calculate action no longer blocks on unfilled optional inputs (`_get_missing_keys` excludes optionals while the form keeps them editable)

### Changed
- Session recovery: DB verified (alembic stamp `g00000000001`, `calculator_contents` seeded with 108 rows); PROJECT_STATE.md metadata refreshed (600/600 tests)

- **Native section albums**: drug sections with multiple assigned images are now sent as a Telegram `MediaGroup` album, letting the client render its built-in media indicator (replaces synthetic pagination dots entirely)
- Section keyboard travels on a follow-up control message below albums, carrying any section text that exceeded the photo-caption limit

### Removed
- Dot-button carousel (`src/keyboards/carousel.py`, `proto.img:` callback + handler) — no fake pagination buttons are generated anymore

### Changed
- Single-image sections keep the direct photo layout: image + caption + section keyboard in one message

### Fixed
- Calculator list keyboard: short names now pair 2-per-row across full-width rows (`build_name_rows` no longer flushes a pending short button when a long name interrupts) — `[BMI, LONG, ETT]` renders as `[BMI | ETT]` + full-width row
- Calculator result status i18n: handler looked up nonexistent `calc.class.*` keys; now uses existing `calc.classify.*` — Arabic users previously saw untranslated status labels plus missing-key log spam on every calculation
- Stale test assertions updated to the renamed result sections (Case Data / Calculated Metrics / Clinical Assessment / Reference Notes) and to the removed `calc.section.classification` key
- Test isolation: `tests/test_section_images.py` no longer patches the global DB engine at import time (fixture-scoped patch with save/restore, matching `test_drug_import.py`) — fixes 2 functional-test failures when the full suite runs
- `src/core/database/engine.py`: removed broken module-level `asyncio.run(init_db_test())` call (NameError; function was called before definition)
- Dead "📷 Images" button in proto edit view now opens the existing Media Library (`editor.med.list:`) instead of an unhandled `editor.secimg:` callback; unused `AWAIT_SECTION_PHOTO` state removed
- `run.sh`: startup verification now polls up to 120s for log markers scoped to the current attempt (byte-offset based) instead of a fixed 5s whole-log grep — fixes crash-loop on slow devices and false positives from stale markers
- Housekeeping: truncated runaway `bot.log` (was 115 GB), removed stale PID file

### Changed
- Admin media list rows show section assignment badge; new clean-text buttons use i18n keys only (no new emojis)

### Added
- `PROJECT_STATUS.md` — Single source of truth for project state, architecture decisions, priorities, and session protocols
- `ARCHITECTURE.md` — Complete database architecture specification with all 31 tables
- **Calculators module seed**: `src/core/database/seed.py` now seeds the `calculators` (Medical Calculators) module, matching the live database (15 modules total: 5 root + 10 child)
- Non-Negotiable Design Decisions section
- Current Priorities roadmap (8 items)
- Deferred Features list
- Known Technical Debt documentation
- Session Startup and Shutdown checklists
- Module Section Registry documentation
- Media Management workflow documentation
- Git repository initialized with proper `.gitignore`
- Initial Alembic migration (`initial_schema`) creating all 31 tables as single source of truth
- PID file lock in `run.sh` to prevent duplicate bot instances

### Fixed
- Telegram conflict (`telegram.error.Conflict`): Added PID file lock to `run.sh` preventing multiple bot instances from polling simultaneously
- Alembic migration chain: Created proper initial migration (`b00000000001`) with `down_revision=None`; existing migration (`a0334fca3cf2`) updated to depend on it as a no-op
- Documentation consistency: Fixed model count (31), state enum counts (admin: 19, editor: 26, search: 3), table counts (31 total), migration count (2), content table count (5), index list (60 indexes across 22 tables), module count (14 seeded)
- ARCHITECTURE.md: Updated module overview to include all 14 modules (4 root + 10 child); replaced 19-entry index list with complete 60-entry list matching model definitions
- **Bookmarks & Profile buttons**: Fixed callback_data to use `module:` prefix (`module:bookmarks`, `module:profile`) so the existing `module_callback` handler processes them via `_PLACEHOLDER_MODULES` (Issue 1 & 2)
- **Add Topic module list**: Filtered to only show modules present in `MODULE_SECTIONS` registry instead of all active DB modules (Issue 3)
- **Publish action**: `TopicEditorService.publish_topic()` now sets `topic.status_id = 3` (published) alongside the `published_at` timestamp, so published topics appear in the published list and leave the drafts list (Issue 4 & 5)
- **Edit Topics button**: Changed callback_data from `admin.content.edit` (unhandled "Coming Soon") to `editor.list`, routing directly to the existing Topic Editor conversation handler (Issue 6)
- **Admin topic search**: Replaced "Coming Soon" placeholder with a working ConversationHandler flow: prompt → text input → query via `AdminService.search_topics()` → results list with inline buttons linking to topic detail (Issue 7)
- **BUG 1 — Published topics not appearing in Published list**: `TopicService.create_topic()` now sets `published_at` when creating a topic with "published" status (previously only `status_id` was set, leaving `published_at=None`); `publish_topic` editor handler now checks the service return value
- **BUG 2 — Published topics missing editor actions**: `get_editor_section_menu_keyboard()` now accepts `published` parameter; shows "Save Draft | Unpublish" for published topics, "Save Draft | Publish" for drafts; added `unpublish_topic` handler and service method
- **BUG 3 — Edit Topic from admin shows "Send /editor"**: Changed topic detail Edit button callback from `admin.edit:ID` to `editor.list`, routing directly to the Topic Editor; removed dead `edit_topic_instruction_callback` and `edit_topic_menu_callback` handlers

### Changed
- `.gitignore` updated with `.ruff_cache/`, `data/uploads/`, `/tmp/takhedrology.pid`

### Removed
- (nothing yet)

---

## [0.1.0] - 2026-07-17

### Added
- Project initialization with Python 3.12, python-telegram-bot v22, SQLAlchemy 2.0 async, aiosqlite, Alembic, Pydantic v2
- Core database layer: async engine, session factory, BaseModel with timestamps, seed data for 10 reference tables
- 31 SQLAlchemy ORM models: reference tables (10), core tables (4), module-specific detail tables (6), content tables (5), junction tables (6)
- User registration and role management (student/admin)
- `/start` command handler with user onboarding
- Main menu navigation with module selection buttons
- Topic browsing by module with content viewer
- Dynamic section-based topic viewer loading from `module_sections.py` registry
- Multi-strategy search: exact match, prefix, partial (LIKE), fuzzy (SequenceMatcher) with mock data fallback
- Admin panel: dashboard with stats, content management, paginated topic lists, topic detail view
- Topic editor: section-based editing with upsert functionality
- Settings handler: language switching between English and Arabic
- Internationalization system: JSON locale files (en, ar), 219 translation keys, type-safe `Keys` enum
- 6 keyboard builders: main_menu, admin, editor, search, settings, module
- 3 ConversationHandler state enums: admin (19 states), editor (26 states), search (3 states)
- Logging system with configurable level and file output
- `pyproject.toml` with ruff, mypy, pytest configuration
- `ARCHITECTURE.md` — Database architecture specification (v1.0.0)
- `README.md` — Project documentation with setup instructions

### Known Issues
- `MissingGreenlet` error: SQLAlchemy lazy-load occurring outside async context
- Mock search fallback active (40+ hardcoded items when DB is empty)
- 11 feature modules scaffolded but empty
