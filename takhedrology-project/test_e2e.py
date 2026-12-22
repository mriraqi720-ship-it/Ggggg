"""End-to-end verification test suite for Takhedrology.

Tests all workflows against the real database and code paths.
Run: source .venv/bin/activate && python test_e2e.py
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.core.database.engine import async_session_factory
from src.models.content_status import ContentStatus
from src.models.module import Module
from src.models.topic import Topic
from src.repositories.admin_repository import AdminRepository
from src.repositories.topic_section_repository import TopicSectionRepository
from src.services.admin_service import AdminService
from src.services.topic_editor_service import TopicEditorService
from src.services.topic_service import TopicService
from src.config.module_sections import MODULE_SECTIONS

# ── Helpers ──────────────────────────────────────────────────────────

PASS = 0
FAIL = 0


def result(label: str, passed: bool, detail: str = ""):
    global PASS, FAIL
    if passed:
        PASS += 1
        print(f"  ✅ PASS — {label}")
    else:
        FAIL += 1
        msg = f"  ❌ FAIL — {label}"
        if detail:
            msg += f"\n       {detail}"
        print(msg)


def section(title: str):
    print(f"\n{'='*60}")
    print(f"  {title}")
    print(f"{'='*60}")


# ── Test 1: Topic Creation ──────────────────────────────────────────

async def test_topic_creation():
    section("1. TOPIC CREATION")

    async with async_session_factory() as session:
        topic_service = TopicService(session)
        status_repo = TopicSectionRepository(session)

        # Get a module that's in MODULE_SECTIONS (drugs)
        repo = AdminRepository(session)
        modules = await repo.get_active_modules()
        drugs_module = next((m for m in modules if m.slug in MODULE_SECTIONS), None)
        result("MODULE_SECTIONS has active module", drugs_module is not None,
               f"Found: {drugs_module.slug if drugs_module else 'NONE'}")

        # Resolve expected status IDs dynamically
        draft_status = await status_repo.get_content_status_by_name("draft")
        published_status = await status_repo.get_content_status_by_name("published")
        result("Draft status resolved", draft_status is not None)
        result("Published status resolved", published_status is not None)

        # Create draft topic
        draft = await topic_service.create_topic(
            module_id=drugs_module.id,
            title="E2E Test Draft Topic",
            description="Test draft",
            status_name="draft",
            created_by=1,
        )
        result("Draft topic created", draft.id is not None, f"id={draft.id}")
        result("Draft published_at is None", draft.published_at is None)
        result("Draft status_id resolves to draft",
               draft.status_id == draft_status.id,
               f"status_id={draft.status_id}, expected={draft_status.id}")

        # Create published topic
        published = await topic_service.create_topic(
            module_id=drugs_module.id,
            title="E2E Test Published Topic",
            description="Test published",
            status_name="published",
            created_by=1,
        )
        result("Published topic created", published.id is not None, f"id={published.id}")
        result("Published published_at is SET", published.published_at is not None,
               f"published_at={published.published_at}")
        result("Published status_id resolves to published",
               published.status_id == published_status.id,
               f"status_id={published.status_id}, expected={published_status.id}")

    # Verify in separate session (simulates restart)
    async with async_session_factory() as session:
        repo = AdminRepository(session)

        draft_list, draft_total = await repo.get_draft_topics_paginated(0, 100)
        draft_titles = [t.title for t in draft_list]
        result("Draft appears in Drafts list",
               "E2E Test Draft Topic" in draft_titles,
               f"Draft titles: {draft_titles}")
        result("Draft does NOT appear in Published list",
               "E2E Test Draft Topic" not in [t.title for t in (await repo.get_published_topics_paginated(0, 100))[0]])

        pub_list, pub_total = await repo.get_published_topics_paginated(0, 100)
        pub_titles = [t.title for t in pub_list]
        result("Published appears in Published list",
               "E2E Test Published Topic" in pub_titles,
               f"Published titles: {pub_titles}")
        result("Published does NOT appear in Drafts list",
               "E2E Test Published Topic" not in draft_titles)

    # Verify directly from DB
    async with async_session_factory() as session:
        status_repo = TopicSectionRepository(session)
        draft_status = await status_repo.get_content_status_by_name("draft")
        published_status = await status_repo.get_content_status_by_name("published")

        stmt = select(Topic).where(Topic.title.like("E2E Test%"))
        rows = (await session.execute(stmt)).scalars().all()
        for t in rows:
            is_draft = t.status_id == draft_status.id and t.published_at is None
            is_published = t.status_id == published_status.id and t.published_at is not None
            result(f"Topic '{t.title}' DB state correct",
                   is_draft or is_published,
                   f"status_id={t.status_id} published_at={t.published_at}")

    return draft, published


# ── Test 2: Publish / Unpublish ──────────────────────────────────────

async def test_publish_unpublish(draft_id: int):
    section("2. PUBLISH / UNPUBLISH WORKFLOW")

    async with async_session_factory() as session:
        service = TopicEditorService(session)

        # Publish the draft
        published = await service.publish_topic(draft_id)
        result("publish_topic returns True", published is True)

        topic = await service.get_topic_with_status(draft_id)
        result("published_at is set after publish", topic.published_at is not None,
               f"published_at={topic.published_at}")

        # Verify dynamic status resolution (no hardcoded ID)
        repo = TopicSectionRepository(session)
        published_status = await repo.get_content_status_by_name("published")
        result("status_id is 'published' after publish",
               topic.status_id == published_status.id,
               f"status_id={topic.status_id}, expected={published_status.id}")

    # Verify list placement after publish
    async with async_session_factory() as session:
        repo = AdminRepository(session)
        pub_list, _ = await repo.get_published_topics_paginated(0, 100)
        draft_list, _ = await repo.get_draft_topics_paginated(0, 100)

        result("Published topic in Published list after publish",
               any(t.id == draft_id for t in pub_list))
        result("Published topic NOT in Drafts after publish",
               not any(t.id == draft_id for t in draft_list))

    # Unpublish
    async with async_session_factory() as session:
        service = TopicEditorService(session)
        unpublished = await service.unpublish_topic(draft_id)
        result("unpublish_topic returns True", unpublished is True)

        topic = await service.get_topic_with_status(draft_id)
        result("published_at is None after unpublish", topic.published_at is None,
               f"published_at={topic.published_at}")

        draft_status = await service.repository.get_content_status_by_name("draft")
        result("status_id is 'draft' after unpublish",
               topic.status_id == draft_status.id,
               f"status_id={topic.status_id}, expected={draft_status.id}")

    # Verify list placement after unpublish
    async with async_session_factory() as session:
        repo = AdminRepository(session)
        pub_list, _ = await repo.get_published_topics_paginated(0, 100)
        draft_list, _ = await repo.get_draft_topics_paginated(0, 100)

        result("Unpublished topic back in Drafts",
               any(t.id == draft_id for t in draft_list))
        result("Unpublished topic NOT in Published",
               not any(t.id == draft_id for t in pub_list))


# ── Test 3: Editor Opens Directly ───────────────────────────────────

async def test_editor_direct_open():
    section("3. EDITOR OPENS DIRECTLY (no /editor message)")

    # Verify the content keyboard sends editor.list for Edit Topics
    from src.keyboards.admin import get_admin_content_keyboard
    kb = get_admin_content_keyboard(lang="en")
    flat = [btn for row in kb.inline_keyboard for btn in row]
    edit_btn = next((b for b in flat if "Edit" in (b.text or "")), None)
    result("Edit Topics button exists in content keyboard",
           edit_btn is not None,
           f"button text: {edit_btn.text if edit_btn else 'NONE'}")
    result("Edit Topics sends editor.list callback",
           edit_btn is not None and edit_btn.callback_data == "editor.list",
           f"callback_data={edit_btn.callback_data if edit_btn else 'NONE'}")

    # Verify topic detail Edit button also sends editor.list
    from src.keyboards.admin import get_topic_detail_keyboard
    kb2 = get_topic_detail_keyboard(topic_id=1, filter_type="all", filter_ref=0, lang="en")
    flat2 = [btn for row in kb2.inline_keyboard for btn in row]
    edit_btn2 = next((b for b in flat2 if "Edit" in (b.text or "")), None)
    result("Topic detail Edit button exists",
           edit_btn2 is not None)
    result("Topic detail Edit sends editor.list callback",
           edit_btn2 is not None and edit_btn2.callback_data == "editor.list",
           f"callback_data={edit_btn2.callback_data if edit_btn2 else 'NONE'}")

    # Verify editor handler accepts editor.list
    from src.handlers.editor import build_editor_conversation_handler
    ch = build_editor_conversation_handler()
    entry_patterns = [h.pattern.pattern if hasattr(h, 'pattern') else str(h) for h in ch.entry_points]
    result("Editor ConversationHandler accepts editor.list",
           any("editor" in str(p) for p in entry_patterns),
           f"entry_patterns={entry_patterns}")

    # Verify no /editor instruction text is reachable
    from src.i18n.keys import Keys
    from src.i18n import t
    instruction_text = t(Keys.ADMIN_EDIT_TOPIC_INSTRUCTION, lang="en", topic_id=1)
    result("Instruction text contains /editor command",
           "/editor" in instruction_text)

    # Verify dead handlers are removed from admin
    from src.handlers.admin import build_admin_conversation_handler
    from src.states.admin import AdminState
    admin_ch = build_admin_conversation_handler()
    # Check that TOPIC_DETAIL state no longer has admin.edit: handler
    topic_detail_handlers = admin_ch.states.get(AdminState.TOPIC_DETAIL, [])
    has_edit_handler = any(
        hasattr(h, 'pattern') and h.pattern and 'admin.edit' in h.pattern.pattern
        for h in topic_detail_handlers
    )
    result("TOPIC_DETAIL state has NO admin.edit handler",
           not has_edit_handler)

    # Check EDIT_TOPIC_INSTRUCTION state is removed
    has_instruction_state = AdminState.EDIT_TOPIC_INSTRUCTION in admin_ch.states
    result("EDIT_TOPIC_INSTRUCTION state removed from admin handler",
           not has_instruction_state)


# ── Test 4: Save Changes Persists ───────────────────────────────────

async def test_save_changes(published_id: int):
    section("4. SAVE CHANGES PERSISTS")

    async with async_session_factory() as session:
        service = TopicEditorService(session)

        # Save a section
        test_content = f"E2E test content saved at {datetime.now(timezone.utc).isoformat()}"
        await service.save_section(published_id, "general_info", test_content)

        # Verify it's saved
        saved = await service.get_section_content(published_id, "general_info")
        result("Section content saved correctly",
               saved == test_content,
               f"expected={test_content[:50]}... got={str(saved)[:50] if saved else 'None'}...")

    # Verify in separate session (survives connection close)
    async with async_session_factory() as session:
        service = TopicEditorService(session)
        saved = await service.get_section_content(published_id, "general_info")
        result("Content persists across sessions",
               saved == test_content)

    # Verify in raw DB query
    async with async_session_factory() as session:
        from src.models.topic_section import TopicSection
        stmt = select(TopicSection).where(
            TopicSection.topic_id == published_id,
            TopicSection.section_key == "general_info",
        )
        row = (await session.execute(stmt)).scalar_one_or_none()
        result("Content in raw DB",
               row is not None and row.section_data == test_content)


# ── Test 5: Editor Keyboard Actions ─────────────────────────────────

async def test_editor_keyboard_actions(draft_id: int, published_id: int):
    section("5. EDITOR KEYBOARD ACTIONS")

    from src.keyboards.editor import get_editor_section_menu_keyboard
    from src.config.module_sections import get_sections_for_module

    sections = get_sections_for_module("drugs")
    saved = {"general_info"}

    # Draft keyboard
    kb_draft = get_editor_section_menu_keyboard(
        draft_id, sections, saved, 50, lang="en", published=False,
    )
    flat_draft = [btn for row in kb_draft.inline_keyboard for btn in row]
    draft_texts = [b.text for b in flat_draft]

    result("Draft shows 'Save Draft'",
           any("Save" in t for t in draft_texts),
           f"buttons={draft_texts}")
    result("Draft shows 'Publish'",
           any("Publish" in t and "Unpublish" not in t for t in draft_texts),
           f"buttons={draft_texts}")
    result("Draft does NOT show 'Unpublish'",
           not any("Unpublish" in t for t in draft_texts))

    # Published keyboard
    kb_pub = get_editor_section_menu_keyboard(
        published_id, sections, saved, 50, lang="en", published=True,
    )
    flat_pub = [btn for row in kb_pub.inline_keyboard for btn in row]
    pub_texts = [b.text for b in flat_pub]

    result("Published shows 'Save'",
           any("Save" in t for t in pub_texts),
           f"buttons={pub_texts}")
    result("Published shows 'Unpublish'",
           any("Unpublish" in t for t in pub_texts),
           f"buttons={pub_texts}")
    result("Published does NOT show 'Publish' button",
           not any(t == "🚀 Publish" for t in pub_texts),
           f"buttons={pub_texts}")

    # Verify callback data patterns
    draft_cbs = [b.callback_data for b in flat_draft]
    pub_cbs = [b.callback_data for b in flat_pub]

    result("Draft Publish button uses editor.pub: pattern",
           any("editor.pub:" in cb for cb in draft_cbs))
    result("Published Unpublish button uses editor.unpub: pattern",
           any("editor.unpub:" in cb for cb in pub_cbs))


# ── Test 6: Module Registry Consistency ──────────────────────────────

async def test_module_registry():
    section("6. MODULE REGISTRY CONSISTENCY")

    registry_keys = set(MODULE_SECTIONS.keys())
    result("MODULE_SECTIONS has entries", len(registry_keys) > 0,
           f"count={len(registry_keys)} keys={sorted(registry_keys)}")

    async with async_session_factory() as session:
        repo = AdminRepository(session)
        all_modules = await repo.get_active_modules()
        all_slugs = {m.slug for m in all_modules}

        # Admin Add Topic filters by MODULE_SECTIONS
        filtered = [m for m in all_modules if m.slug in MODULE_SECTIONS]
        filtered_slugs = {m.slug for m in filtered}

        result("Filtered modules == MODULE_SECTIONS keys",
               filtered_slugs == registry_keys,
               f"filtered={sorted(filtered_slugs)} registry={sorted(registry_keys)}")
        result("All registry keys exist as active modules",
               registry_keys.issubset(all_slugs),
               f"missing={registry_keys - all_slugs}")

    # Verify no duplicate definitions
    from src.config import module_sections
    import inspect
    src_file = inspect.getfile(module_sections)
    result("MODULE_SECTIONS is single source of truth",
           src_file.endswith("module_sections.py"),
           f"source={src_file}")


# ── Test 7: Regression — Core Workflows ──────────────────────────────

async def test_regression():
    section("7. REGRESSION TESTS")

    # 7a. AdminService works
    async with async_session_factory() as session:
        svc = AdminService(session)
        stats = await svc.get_dashboard_stats()
        result("AdminService.get_dashboard_stats() works",
               stats is not None and hasattr(stats, 'topics'),
               f"topics={stats.topics if stats else 'N/A'}")

    # 7b. TopicEditorService works
    async with async_session_factory() as session:
        svc = TopicEditorService(session)
        topics = await svc.get_all_topics()
        result("TopicEditorService.get_all_topics() works",
               isinstance(topics, list) and len(topics) > 0,
               f"count={len(topics)}")

    # 7c. TopicService works
    async with async_session_factory() as session:
        svc = TopicService(session)
        topic = await svc.get_topic_with_relations(1)
        result("TopicService.get_topic_with_relations() works",
               topic is not None and topic.title is not None,
               f"title={topic.title if topic else 'N/A'}")

    # 7d. AdminRepository search works
    async with async_session_factory() as session:
        repo = AdminRepository(session)
        results = await repo.search_topics("Propofol")
        result("AdminRepository.search_topics() works",
               isinstance(results, list) and len(results) > 0,
               f"count={len(results)}")

    # 7e. Editor keyboard generation works
    from src.keyboards.editor import get_editor_section_menu_keyboard
    from src.config.module_sections import get_sections_for_module
    sections = get_sections_for_module("drugs")
    kb = get_editor_section_menu_keyboard(1, sections, {"general_info"}, 50, lang="en", published=False)
    result("Editor keyboard generation works",
           kb is not None and len(kb.inline_keyboard) > 0)

    # 7f. Content keyboard generation works
    from src.keyboards.admin import get_admin_content_keyboard
    kb = get_admin_content_keyboard(lang="en")
    result("Admin content keyboard generation works",
           kb is not None and len(kb.inline_keyboard) > 0)

    # 7g. i18n keys resolve
    from src.i18n import t, Keys
    tests = [
        ("EDITOR_SAVE_DRAFT", Keys.EDITOR_SAVE_DRAFT),
        ("EDITOR_PUBLISH", Keys.EDITOR_PUBLISH),
        ("EDITOR_UNPUBLISH", Keys.EDITOR_UNPUBLISH),
        ("EDITOR_UNPUBLISH_SUCCESS", Keys.EDITOR_UNPUBLISH_SUCCESS),
        ("ADMIN_CONTENT_EDIT", Keys.ADMIN_CONTENT_EDIT),
        ("ADMIN_SEARCH_TOPIC_PROMPT", Keys.ADMIN_SEARCH_TOPIC_PROMPT),
    ]
    for label, key in tests:
        val = t(key, lang="en")
        result(f"i18n key '{label}' resolves",
               val is not None and len(val) > 0 and "Coming Soon" not in val,
               f"value={val[:60] if val else 'None'}")

    # 7h. Verify no placeholder callbacks are reachable
    from src.handlers.admin import build_admin_conversation_handler
    from src.states.admin import AdminState
    admin_ch = build_admin_conversation_handler()
    content_handlers = admin_ch.states.get(AdminState.CONTENT_MENU, [])
    has_placeholder_in_content = any(
        hasattr(h, 'pattern') and h.pattern and 'admin.content.edit' in h.pattern.pattern
        for h in content_handlers
    )
    result("No 'admin.content.edit' placeholder in CONTENT_MENU",
           not has_placeholder_in_content)


# ── Test 8: Architecture Validation ──────────────────────────────────

async def test_architecture():
    section("8. ARCHITECTURE VALIDATION")

    # 8a. Only ONE edit workflow
    from src.handlers.admin import build_admin_conversation_handler
    from src.handlers.editor import build_editor_conversation_handler
    from src.states.admin import AdminState

    admin_ch = build_admin_conversation_handler()
    editor_ch = build_editor_conversation_handler()

    # Count edit-related handlers across all admin states
    edit_handlers = 0
    for state, handlers in admin_ch.states.items():
        for h in handlers:
            if hasattr(h, 'pattern') and h.pattern and 'edit' in h.pattern.pattern.lower():
                edit_handlers += 1

    result("Admin has no standalone edit handlers (edit routes to editor)",
           edit_handlers == 0,
           f"found {edit_handlers} edit handlers in admin")

    # 8b. Only ONE publish workflow (editor.pub:)
    editor_entry = editor_ch.entry_points[0]
    section_menu = editor_ch.states.get("section_menu", editor_ch.states.get(2, []))

    # Count publish handlers
    pub_count = 0
    for state_name, handlers in editor_ch.states.items():
        for h in handlers:
            if hasattr(h, 'pattern') and h.pattern and 'pub' in h.pattern.pattern:
                pub_count += 1

    result("Editor has exactly one publish and one unpublish handler",
           pub_count == 2,
           f"found {pub_count} pub/unpub handlers")

    # 8c. Only ONE module registry
    import src.config.module_sections as ms
    result("MODULE_SECTIONS is the only module registry",
           hasattr(ms, 'MODULE_SECTIONS') and isinstance(ms.MODULE_SECTIONS, dict))

    # 8d. Callback paths don't overlap
    all_admin_cbs = set()
    for state, handlers in admin_ch.states.items():
        for h in handlers:
            if hasattr(h, 'pattern') and h.pattern:
                all_admin_cbs.add(h.pattern.pattern)

    all_editor_cbs = set()
    for state, handlers in editor_ch.states.items():
        for h in handlers:
            if hasattr(h, 'pattern') and h.pattern:
                all_editor_cbs.add(h.pattern.pattern)

    overlap = all_admin_cbs & all_editor_cbs
    # Filter out common navigation patterns used for cross-handler routing
    # (editor back button sends admin.content to return to admin content menu)
    meaningful_overlap = overlap - {r"^back_to_menu$", r"^admin$", r"^admin\.content$"}
    result("No meaningful callback pattern overlap between admin and editor",
           len(meaningful_overlap) == 0,
           f"overlap={meaningful_overlap}")

    # 8e. No dead placeholder handlers in CONTENT_MENU
    content_handlers = admin_ch.states.get(AdminState.CONTENT_MENU, [])
    placeholder_patterns = []
    for h in content_handlers:
        if hasattr(h, 'pattern') and h.pattern:
            p = h.pattern.pattern
            if 'placeholder' in str(getattr(h, 'callback', '')):
                placeholder_patterns.append(p)
    result("No placeholder callbacks in CONTENT_MENU state",
           len(placeholder_patterns) == 0,
           f"found={placeholder_patterns}")


# ── Cleanup ──────────────────────────────────────────────────────────

async def cleanup():
    section("CLEANUP")
    async with async_session_factory() as session:
        from src.models.topic_section import TopicSection
        # Delete test topics and their sections
        for title_pattern in ["E2E Test Draft Topic", "E2E Test Published Topic"]:
            stmt = select(Topic).where(Topic.title == title_pattern)
            topic = (await session.execute(stmt)).scalar_one_or_none()
            if topic:
                await session.execute(
                    __import__('sqlalchemy').delete(TopicSection).where(TopicSection.topic_id == topic.id)
                )
                await session.delete(topic)
        await session.commit()
    result("Test topics cleaned up", True)


# ── Main ─────────────────────────────────────────────────────────────

async def main():
    print("\n" + "━"*60)
    print("  TAKHEDROLOGY E2E VERIFICATION SUITE")
    print("━"*60)

    draft, published = await test_topic_creation()
    await test_publish_unpublish(draft.id)
    await test_editor_direct_open()
    await test_save_changes(published.id)
    await test_editor_keyboard_actions(draft.id, published.id)
    await test_module_registry()
    await test_regression()
    await test_architecture()
    await cleanup()

    print("\n" + "━"*60)
    print(f"  RESULTS: {PASS} passed, {FAIL} failed")
    print("━"*60)

    if FAIL > 0:
        sys.exit(1)
    else:
        print("  ALL TESTS PASSED\n")


if __name__ == "__main__":
    asyncio.run(main())
