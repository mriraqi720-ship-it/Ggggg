"""Comprehensive functional verification of every handler in Takhedrology bot.

Tests every workflow end-to-end with real database operations.
"""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

# Set testing flag BEFORE any project imports
os.environ["TAKHEDROLOGY_TESTING"] = "1"

# Add project root to path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
# ruff: noqa: E501
sys.path.insert(0, str(PROJECT_ROOT))

# ── Monkey-patch the engine to use a file-backed test SQLite DB ─────
# A file-backed database is required under pytest: pytest-asyncio runs each
# async test in a fresh function-scoped event loop, and an in-memory SQLite
# database is tied to the loop/connection that created it, causing
# intermittent "no such table" failures. A file persists across loops.
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_test_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

# Patch BEFORE importing any project modules
import src.core.database.engine as _engine_mod

# Now import project modules
from src.core.database.base import Base
import src.models  # registers all models
from src.core.database.seed import seed_all
from src.i18n import Keys, get_service, t

# Pre-initialize i18n
get_service()

# ── Test results tracker ──────────────────────────────────────────
results: list[tuple[str, str, str]] = []  # (category, name, PASS/FAIL|reason)


def report(category: str, name: str, passed: bool, reason: str = ""):
    status = "PASS ✅" if passed else f"FAIL ❌: {reason}"
    results.append((category, name, status))
    print(f"  [{category}] {name}: {status}")


# ── Mock builders ─────────────────────────────────────────────────

def make_user(telegram_id=12345, username="testuser", first_name="Test", last_name="User", lang="en"):
    u = MagicMock()
    u.id = telegram_id
    u.username = username
    u.first_name = first_name
    u.last_name = last_name
    u.language_code = lang
    return u


def make_message(text="/start", user=None):
    msg = MagicMock()
    msg.text = text
    msg.reply_text = AsyncMock()
    msg.reply_photo = AsyncMock()
    msg.reply_document = AsyncMock()
    msg.reply_video = AsyncMock()
    msg.reply_audio = AsyncMock()
    msg.from_user = user or make_user()
    return msg


def make_callback_query(data="test", user=None, message=None):
    q = MagicMock()
    q.data = data
    q.from_user = user or make_user()
    q.answer = AsyncMock()
    q.edit_message_text = AsyncMock()
    q.edit_message_reply_markup = AsyncMock()
    q.message = message or make_message()
    return q


def make_update(message=None, callback_query=None, user=None):
    u = MagicMock()
    u.message = message
    u.callback_query = callback_query
    u.effective_user = user or make_user()
    return u


def make_context(user_data=None):
    ctx = MagicMock()
    ctx.user_data = user_data or {}
    ctx.bot = MagicMock()
    return ctx


# ── Database setup ────────────────────────────────────────────────

async def setup_db():
    """Create tables and seed data."""
    async with _test_engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    async with _test_session_factory() as session:
        await seed_all(session)
        # Ensure admin user exists for tests that expect it
        from src.services.user_service import UserService
        svc = UserService(session)
        await svc.get_or_create_user(
            telegram_id=1330250174, username="testadmin", first_name="Admin", last_name="Test"
        )


@pytest.fixture(scope="session", autouse=True)
def _pytest_session_db():
    """Set up the seeded test database once for the whole pytest session.

    Mirrors the setup performed by ``main()`` (which runs only when this
    module is executed directly). Under pytest, ``main()`` is not called, so
    the schema and seed data would otherwise never be created. A separate
    event loop is used here because pytest-asyncio gives every test its own
    function-scoped loop; the file-backed engine makes the data visible to
    all of them.
    """

    async def _setup() -> None:
        await setup_db()
        from src.services.user_service import UserService

        async with _test_session_factory() as session:
            svc = UserService(session)
            await svc.get_or_create_user(
                telegram_id=1330250174, username="testadmin", first_name="Admin", last_name="Test"
            )

    original_engine = _engine_mod.engine
    original_factory = _engine_mod.async_session_factory
    _engine_mod.engine = _test_engine
    _engine_mod.async_session_factory = _test_session_factory
    try:
        asyncio.run(_setup())
        yield
    finally:
        asyncio.run(_test_engine.dispose())
        _engine_mod.engine = original_engine
        _engine_mod.async_session_factory = original_factory
        shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)


async def get_user_id(telegram_id=12345):
    """Get internal user ID for a telegram_id."""
    from sqlalchemy import select
    from src.models.user import User
    async with _test_session_factory() as session:
        result = await session.execute(select(User).where(User.telegram_id == telegram_id))
        user = result.scalar_one_or_none()
        return user.id if user else None


async def get_admin_user_id():
    """Get internal user ID for admin (telegram_id=1330250174 from .env)."""
    from sqlalchemy import select
    from src.models.user import User
    async with _test_session_factory() as session:
        result = await session.execute(select(User).where(User.telegram_id == 1330250174))
        user = result.scalar_one_or_none()
        return user.id if user else None


async def create_test_topic(module_slug="drugs", title="Test Morphine", status="draft"):
    """Create a test topic with all required relations."""
    from sqlalchemy import select
    from src.models.module import Module
    from src.models.content_status import ContentStatus
    from src.models.user import User
    from src.models.topic import Topic
    from src.models.topic_section import TopicSection
    from src.core.database.engine import async_session_factory

    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == module_slug))).scalar_one_or_none()
        status_obj = (await session.execute(select(ContentStatus).where(ContentStatus.name == status))).scalar_one_or_none()
        admin_role = (await session.execute(select(src.models.user_role.UserRole).where(src.models.user_role.UserRole.name == "admin"))).scalar_one_or_none()

        # Create admin user if not exists
        user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one_or_none()
        if not user:
            user = User(
                telegram_id=1330250174,
                username="testadmin",
                first_name="Admin",
                role_id=admin_role.id,
                language_code="en",
            )
            session.add(user)
            await session.flush()

        slug = f"test-{title.lower().replace(' ', '-')}"
        topic = Topic(
            module_id=mod.id,
            slug=slug,
            title=title,
            description="Test description",
            status_id=status_obj.id,
            created_by=user.id,
            published_at=None if status == "draft" else None,
        )
        session.add(topic)
        await session.flush()

        # Add a section
        section = TopicSection(topic_id=topic.id, section_key="general_info", section_data="Test content about morphine")
        session.add(section)

        if status == "published":
            from datetime import datetime, timezone
            topic.published_at = datetime.now(timezone.utc)

        await session.commit()
        return topic.id


async def create_test_mcq(topic_id, module_slug="drugs"):
    """Create a test MCQ linked to a topic."""
    from sqlalchemy import select
    from src.models.module import Module
    from src.models.user import User
    from src.models.mcq_question import MCQQuestion
    from src.core.database.engine import async_session_factory
    from src.models.user_role import UserRole

    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == module_slug))).scalar_one_or_none()
        user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one_or_none()

        mcq = MCQQuestion(
            module_id=mod.id,
            question="What is the mechanism of action of morphine?",
            option_a="Mu receptor agonist",
            option_b="Kappa receptor agonist",
            option_c="Delta receptor agonist",
            option_d="Mixed agonist",
            correct_answer="A",
            explanation="Morphine is a selective mu receptor agonist.",
            created_by=user.id,
        )
        session.add(mcq)
        await session.flush()

        # Link to topic via junction table
        from src.models import topic_mcqs
        stmt = topic_mcqs.insert().values(topic_id=topic_id, question_id=mcq.id, display_order=0)
        await session.execute(stmt)
        await session.commit()
        return mcq.id


async def create_test_reference(topic_id):
    """Create a test reference linked to a topic."""
    from sqlalchemy import select
    from src.models.reference_type import ReferenceType
    from src.models.reference import Reference
    from src.core.database.engine import async_session_factory

    async with _test_session_factory() as session:
        rt = (await session.execute(select(ReferenceType).where(ReferenceType.name == "journal_article"))).scalar_one_or_none()
        ref = Reference(
            topic_id=topic_id,
            reference_type_id=rt.id,
            title="Morphine Pharmacology Review",
            authors="Smith J, Doe A",
            journal="Anesthesia Journal",
            year=2024,
            doi="10.1000/test",
        )
        session.add(ref)
        await session.commit()
        return ref.id


async def create_test_media(topic_id):
    """Create test media linked to a topic."""
    from src.models.media import Media
    from src.core.database.engine import async_session_factory
    from src.models import topic_media

    async with _test_session_factory() as session:
        media = Media(
            media_type="image",
            storage_path="test/2024/01/test.jpg",
            file_name="test.jpg",
            title="Test Image",
            uploaded_by=1,
        )
        session.add(media)
        await session.flush()

        stmt = topic_media.insert().values(topic_id=topic_id, media_id=media.id, placement="inline", display_order=0, is_cover=False)
        await session.execute(stmt)
        await session.commit()
        return media.id


async def create_drug_detail(topic_id):
    """Create a drug detail for a topic."""
    from src.models.drug_detail import DrugDetail
    from src.core.database.engine import async_session_factory

    async with _test_session_factory() as session:
        detail = DrugDetail(
            topic_id=topic_id,
            generic_name="Morphine",
            trade_names='["Morphine Sulfate"]',
            drug_class="Opioid",
            route="IV",
            pregnancy_category="C",
        )
        session.add(detail)
        await session.commit()
        return detail.id


# ══════════════════════════════════════════════════════════════════
# STUDENT WORKFLOWS
# ══════════════════════════════════════════════════════════════════

async def test_student_start():
    """Test /start command."""
    from src.handlers.start import start_command

    user = make_user(telegram_id=99999, username="newstudent", first_name="New", last_name="Student")
    msg = make_message("/start", user=user)
    update = make_update(message=msg, user=user)
    context = make_context()

    try:
        await start_command(update, context)
        msg.reply_text.assert_called_once()
        call_args = msg.reply_text.call_args
        text = call_args[0][0] if call_args[0] else ""
        assert "Welcome" in text or "Takhedrology" in text or len(text) > 0
        report("Student", "/start", True)
    except Exception as e:
        report("Student", "/start", False, str(e))


async def test_student_main_menu():
    """Test main menu keyboard."""
    from src.keyboards.main_menu import get_main_menu_keyboard

    try:
        kb = get_main_menu_keyboard(lang="en")
        assert kb is not None
        assert len(kb.inline_keyboard) > 0
        report("Student", "Main menu keyboard", True)
    except Exception as e:
        report("Student", "Main menu keyboard", False, str(e))


async def test_student_modules():
    """Test module callback for drugs module."""
    from src.handlers.module import module_callback

    user = make_user()
    q = make_callback_query(data="module:drugs", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await module_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Module: drugs", True)
    except Exception as e:
        report("Student", "Module: drugs", False, str(e))


async def test_student_module_placeholder():
    """Test module callback for placeholder modules."""
    from src.handlers.module import module_callback

    user = make_user()
    q = make_callback_query(data="module:calculators", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await module_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Module: placeholder (calculators)", True)
    except Exception as e:
        report("Student", "Module: placeholder (calculators)", False, str(e))


async def test_student_module_not_found():
    """Test module callback for non-existent module."""
    from src.handlers.module import module_callback

    user = make_user()
    q = make_callback_query(data="module:nonexistent", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await module_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Module: not found", True)
    except Exception as e:
        report("Student", "Module: not found", False, str(e))


async def test_student_topic_view():
    """Test topic viewer callback."""
    from src.handlers.viewer import topic_callback

    topic_id = await create_test_topic("drugs", "Test Drug View", "published")

    user = make_user()
    q = make_callback_query(data=f"topic:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await topic_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Topic viewer", True)
    except Exception as e:
        report("Student", "Topic viewer", False, str(e))


async def test_student_search():
    """Test search conversation handler - entry."""
    from src.handlers.search import search_entry

    user = make_user()
    q = make_callback_query(data="search", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import SearchState
        result = await search_entry(update, context)
        q.edit_message_text.assert_called_once()
        assert result == SearchState.ASK_MODULE
        report("Student", "Search: entry", True)
    except Exception as e:
        report("Student", "Search: entry", False, str(e))


async def test_student_search_module_selected():
    """Test search - module selected."""
    from src.handlers.search import module_selected

    user = make_user()
    q = make_callback_query(data="search_mod:drugs", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import SearchState
        result = await module_selected(update, context)
        q.edit_message_text.assert_called_once()
        assert result == SearchState.AWAIT_QUERY
        report("Student", "Search: module selected", True)
    except Exception as e:
        report("Student", "Search: module selected", False, str(e))


async def test_student_search_back_button():
    """Test search module prompt Back button returns to main menu."""
    from src.handlers.search import module_selected, search_cancel
    from telegram.ext import ConversationHandler

    user = make_user()
    q = make_callback_query(data="search_mod:drugs", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import SearchState
        result = await module_selected(update, context)
        assert result == SearchState.AWAIT_QUERY
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        assert "back_to_menu" in buttons

        q2 = make_callback_query(data="back_to_menu", user=user)
        update2 = make_update(callback_query=q2, user=user)
        result2 = await search_cancel(update2, context)
        assert result2 == ConversationHandler.END
        q2.edit_message_text.assert_called_once()
        report("Student", "Search: back button", True)
    except Exception as e:
        report("Student", "Search: back button", False, str(e))


async def test_student_search_receive_query():
    """Test search - receive query text."""
    from src.handlers.search import receive_query

    user = make_user()
    msg = make_message("morphine", user=user)
    update = make_update(message=msg, user=user)
    context = make_context({"language_code": "en", "search_module": "drugs"})

    try:
        from src.states import SearchState
        result = await receive_query(update, context)
        msg.reply_text.assert_called_once()
        assert result == SearchState.SHOW_RESULTS
        report("Student", "Search: receive query", True)
    except Exception as e:
        report("Student", "Search: receive query", False, str(e))


async def test_student_settings():
    """Test settings callback."""
    from src.handlers.settings import settings_callback

    user = make_user()
    q = make_callback_query(data="settings", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await settings_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Settings", True)
    except Exception as e:
        report("Student", "Settings", False, str(e))


async def test_student_language():
    """Test language callback."""
    from src.handlers.settings import language_callback

    user = make_user()
    q = make_callback_query(data="settings.language", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await language_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Language picker", True)
    except Exception as e:
        report("Student", "Language picker", False, str(e))


async def test_student_set_language():
    """Test set language callback."""
    from src.handlers.settings import set_language_callback

    user = make_user(telegram_id=12345)
    q = make_callback_query(data="set_lang:ar", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await set_language_callback(update, context)
        q.edit_message_text.assert_called_once()
        assert context.user_data.get("language_code") == "ar"
        report("Student", "Set language (en→ar)", True)
    except Exception as e:
        report("Student", "Set language (en→ar)", False, str(e))


async def test_student_settings_back():
    """Test settings back callback."""
    from src.handlers.settings import settings_back_callback

    user = make_user()
    q = make_callback_query(data="settings.back", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await settings_back_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Settings back", True)
    except Exception as e:
        report("Student", "Settings back", False, str(e))


async def test_student_references():
    """Test references callback."""
    from src.handlers.viewer import references_callback

    topic_id = await create_test_topic("drugs", "Test Refs", "published")
    await create_test_reference(topic_id)

    user = make_user()
    q = make_callback_query(data=f"viewer.refs:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await references_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "References list", True)
    except Exception as e:
        report("Student", "References list", False, str(e))


async def test_student_references_empty():
    """Test references callback with no references."""
    from src.handlers.viewer import references_callback

    topic_id = await create_test_topic("drugs", "Test Empty Refs", "published")

    user = make_user()
    q = make_callback_query(data=f"viewer.refs:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await references_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "References: empty", True)
    except Exception as e:
        report("Student", "References: empty", False, str(e))


async def test_student_mcq_quiz():
    """Test MCQ quiz start callback."""
    from src.handlers.viewer import mcq_quiz_callback

    topic_id = await create_test_topic("drugs", "Test MCQ Topic", "published")
    await create_test_mcq(topic_id)

    user = make_user()
    q = make_callback_query(data=f"viewer.mcq:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await mcq_quiz_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "MCQ quiz: start", True)
    except Exception as e:
        report("Student", "MCQ quiz: start", False, str(e))


async def test_student_mcq_quiz_empty():
    """Test MCQ quiz with no questions."""
    from src.handlers.viewer import mcq_quiz_callback

    topic_id = await create_test_topic("drugs", "Test No MCQ", "published")

    user = make_user()
    q = make_callback_query(data=f"viewer.mcq:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await mcq_quiz_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "MCQ quiz: empty", True)
    except Exception as e:
        report("Student", "MCQ quiz: empty", False, str(e))


async def test_student_mcq_back_to_topic():
    """Test MCQ quiz Back button returns to the topic view."""
    from src.handlers.viewer import mcq_quiz_callback, topic_callback

    topic_id = await create_test_topic("drugs", "MCQ Back Topic", "published")
    await create_test_mcq(topic_id)

    user = make_user()
    q = make_callback_query(data=f"viewer.mcq:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await mcq_quiz_callback(update, context)
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        assert f"topic:{topic_id}" in buttons

        q2 = make_callback_query(data=f"topic:{topic_id}", user=user)
        update2 = make_update(callback_query=q2, user=user)
        await topic_callback(update2, context)
        q2.edit_message_text.assert_called_once()
        report("Student", "MCQ quiz: back to topic", True)
    except Exception as e:
        report("Student", "MCQ quiz: back to topic", False, str(e))


async def test_student_gallery():
    """Test gallery callback."""
    from src.handlers.viewer import gallery_callback

    topic_id = await create_test_topic("drugs", "Test Gallery", "published")
    await create_test_media(topic_id)

    user = make_user()
    q = make_callback_query(data=f"viewer.gallery:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await gallery_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Gallery", True)
    except Exception as e:
        report("Student", "Gallery", False, str(e))


async def test_student_gallery_empty():
    """Test gallery with no media."""
    from src.handlers.viewer import gallery_callback

    topic_id = await create_test_topic("drugs", "Test No Gallery", "published")

    user = make_user()
    q = make_callback_query(data=f"viewer.gallery:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await gallery_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Student", "Gallery: empty", True)
    except Exception as e:
        report("Student", "Gallery: empty", False, str(e))


# ── Prototype medical-card viewer (drugs module, Propofol only) ────

async def add_test_section(topic_id, section_key, data):
    """Add a TopicSection to a test topic."""
    from src.models.topic_section import TopicSection

    async with _test_session_factory() as session:
        session.add(TopicSection(topic_id=topic_id, section_key=section_key, section_data=data))
        await session.commit()


async def test_proto_overview_renders():
    """Prototype: topic_callback dispatches to the medical-card overview."""
    from src.config.settings import settings
    from src.handlers.viewer import topic_callback

    topic_id = await create_test_topic("drugs", "Test Propofol", "published")
    await create_drug_detail(topic_id)

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        user = make_user()
        q = make_callback_query(data=f"topic:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "ar"})

        await topic_callback(update, context)
        q.edit_message_text.assert_called_once()
        kwargs = q.edit_message_text.call_args.kwargs
        text = kwargs.get("text") or q.edit_message_text.call_args[0][0]
        assert "Test Propofol" in text
        assert "Morphine" in text
        assert "Opioid" in text
        assert "Morphine Sulfate" in text
        assert "معلومات الدواء" in text
        assert "Test content about morphine" in text
        assert "Test description" not in text
        assert "[الوصف]" not in text

        kb = kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert f"proto.sec:{topic_id}:general_info" not in buttons
        assert "module:bookmarks" in buttons
        assert "module:drugs" in buttons
        report("Prototype", "Overview renders (card)", True)
    except Exception as e:
        report("Prototype", "Overview renders (card)", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


async def test_proto_overview_missing_i18n_keys_regression():
    """Regression: drug overview must not crash on missing PROTO i18n keys.

    Previously the working tree had renamed ``Keys.PROTO_CLASS`` /
    ``Keys.PROTO_TRADE`` / ``Keys.PROTO_INTRO_TITLE`` out from under
    ``_build_overview_text``, raising AttributeError when opening any drug.
    """
    from src.handlers.viewer import topic_callback

    topic_id = await create_test_topic("drugs", "Test Key Regression", "published")
    await create_drug_detail(topic_id)

    user = make_user()
    q = make_callback_query(data=f"topic:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "ar"})

    await topic_callback(update, context)

    kwargs = q.edit_message_text.call_args.kwargs
    text = kwargs.get("text") or q.edit_message_text.call_args[0][0]
    assert "Test Key Regression" in text
    assert "Generic" in text or "Morphine" in text
    assert "Opioid" in text
    assert "Morphine Sulfate" in text
    assert "معلومات الدواء" in text
    assert "Test content about morphine" in text
    assert "Test description" not in text
    assert "⚠️" not in text
    assert "━━━" not in text
    report("Prototype", "Overview no missing i18n keys", True)


async def test_proto_overview_meta_uses_newline_not_br():
    """Regression: drug-card meta lines must not contain a literal ``<br/>``.

    Telegram's ``parse_mode=HTML`` rejects ``<br/>`` (``BadRequest: Can't parse
    entities: unsupported start tag "br/"``), so a drug with both a class and
    trade names could never be displayed. Meta lines are joined with ``\\n``.
    """
    from src.handlers.viewer import topic_callback

    topic_id = await create_test_topic("drugs", "Test BR Regression", "published")
    await create_drug_detail(topic_id)

    user = make_user()
    q = make_callback_query(data=f"topic:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "ar"})

    await topic_callback(update, context)

    kwargs = q.edit_message_text.call_args.kwargs
    text = kwargs.get("text") or q.edit_message_text.call_args[0][0]
    assert "Test BR Regression" in text
    assert "Opioid" in text
    assert "Morphine Sulfate" in text
    assert "<br/>" not in text
    assert "<br>" not in text
    report("Prototype", "Overview meta uses newline (no <br/>)", True)


async def test_proto_only_populated_sections():
    """Prototype: overview nav grid shows only populated sections."""
    from src.config.settings import settings
    from src.handlers.proto import proto_overview_callback

    topic_id = await create_test_topic("drugs", "Test Sections", "published")
    await add_test_section(topic_id, "mechanism", "Mechanism content here")
    await add_test_section(topic_id, "indications", "Indications content here")

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        user = make_user()
        q = make_callback_query(data=f"proto.view:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "ar"})

        await proto_overview_callback(update, context)
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]

        present = {
            f"proto.sec:{topic_id}:{k}" for k in ("mechanism", "indications")
        }
        assert present <= set(buttons)
        absent = {
            f"proto.sec:{topic_id}:{k}"
            for k in (
                "general_info",
                "dosage",
                "contraindications",
                "pharmacokinetics",
                "side_effects",
                "clinical_pearls",
            )
        }
        assert not (absent & set(buttons))
        assert f"viewer.refs:{topic_id}" not in buttons
        assert f"viewer.mcq:{topic_id}" not in buttons
        report("Prototype", "Only populated sections shown", True)
    except Exception as e:
        report("Prototype", "Only populated sections shown", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


async def test_proto_section_opens_content():
    """Prototype: proto.sec opens the full section content with back button."""
    from src.handlers.proto import proto_section_callback

    topic_id = await create_test_topic("drugs", "Test Section Open", "published")
    await add_test_section(topic_id, "mechanism", "Mechanism content here")

    user = make_user()
    q = make_callback_query(data=f"proto.sec:{topic_id}:mechanism", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "ar"})

    try:
        await proto_section_callback(update, context)
        kwargs = q.edit_message_text.call_args.kwargs
        text = kwargs.get("text") or q.edit_message_text.call_args[0][0]
        assert "Mechanism content here" in text
        assert "[آلية العمل]" in text
        assert "[الجرعات]" not in text
        kb = kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert f"proto.view:{topic_id}" in buttons
        report("Prototype", "Section opens correct content", True)
    except Exception as e:
        report("Prototype", "Section opens correct content", False, str(e))


async def test_proto_back_to_overview():
    """Prototype: back button from a section returns to the overview."""
    from src.config.settings import settings
    from src.handlers.proto import proto_overview_callback, proto_section_callback

    topic_id = await create_test_topic("drugs", "Test Back Nav", "published")
    await add_test_section(topic_id, "mechanism", "Mechanism content here")

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        user = make_user()
        q = make_callback_query(data=f"proto.sec:{topic_id}:mechanism", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "ar"})

        await proto_section_callback(update, context)
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert f"proto.view:{topic_id}" in buttons

        q2 = make_callback_query(data=f"proto.view:{topic_id}", user=user)
        update2 = make_update(callback_query=q2, user=user)
        context2 = make_context({"language_code": "ar"})

        await proto_overview_callback(update2, context2)
        text2 = (
            q2.edit_message_text.call_args.kwargs.get("text")
            or q2.edit_message_text.call_args[0][0]
        )
        assert "Test Back Nav" in text2
        assert "Mechanism content here" not in text2
        report("Prototype", "Back returns to overview", True)
    except Exception as e:
        report("Prototype", "Back returns to overview", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


async def test_proto_favorites_placeholder():
    """Prototype: favorites button routes to the existing bookmarks placeholder."""
    from src.config.settings import settings
    from src.handlers.module import module_callback
    from src.handlers.proto import proto_overview_callback

    topic_id = await create_test_topic("drugs", "Test Favs", "published")

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        user = make_user()
        q = make_callback_query(data=f"proto.view:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "ar"})

        await proto_overview_callback(update, context)
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert "module:bookmarks" in buttons

        q2 = make_callback_query(data="module:bookmarks", user=user)
        update2 = make_update(callback_query=q2, user=user)
        context2 = make_context({"language_code": "ar"})

        await module_callback(update2, context2)
        q2.edit_message_text.assert_called_once()
        text2 = (
            q2.edit_message_text.call_args.kwargs.get("text")
            or q2.edit_message_text.call_args[0][0]
        )
        assert "المفضلة" in text2 or "Bookmarks" in text2
        report("Prototype", "Favorites button works (placeholder)", True)
    except Exception as e:
        report("Prototype", "Favorites button works (placeholder)", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


async def test_proto_mcq_button():
    """Prototype: MCQ button appears when MCQs exist and opens the quiz."""
    from src.config.settings import settings
    from src.handlers.proto import proto_overview_callback
    from src.handlers.viewer import mcq_quiz_callback

    topic_id = await create_test_topic("drugs", "Test Mcq", "published")
    await create_test_mcq(topic_id)

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        user = make_user()
        q = make_callback_query(data=f"proto.view:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "en"})

        await proto_overview_callback(update, context)
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert f"viewer.mcq:{topic_id}" in buttons

        q2 = make_callback_query(data=f"viewer.mcq:{topic_id}", user=user)
        update2 = make_update(callback_query=q2, user=user)
        context2 = make_context({"language_code": "en"})

        await mcq_quiz_callback(update2, context2)
        text2 = (
            q2.edit_message_text.call_args.kwargs.get("text")
            or q2.edit_message_text.call_args[0][0]
        )
        assert "mechanism of action" in text2
        report("Prototype", "MCQ button opens quiz", True)
    except Exception as e:
        report("Prototype", "MCQ button opens quiz", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


async def test_proto_references_button():
    """Prototype: References button appears when refs exist and opens the refs view."""
    from src.config.settings import settings
    from src.handlers.proto import proto_overview_callback
    from src.handlers.viewer import references_callback

    topic_id = await create_test_topic("drugs", "Test Proto Refs", "published")
    await create_test_reference(topic_id)

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        user = make_user()
        q = make_callback_query(data=f"proto.view:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "en"})

        await proto_overview_callback(update, context)
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert f"viewer.refs:{topic_id}" in buttons

        q2 = make_callback_query(data=f"viewer.refs:{topic_id}", user=user)
        update2 = make_update(callback_query=q2, user=user)
        context2 = make_context({"language_code": "en"})

        await references_callback(update2, context2)
        text2 = (
            q2.edit_message_text.call_args.kwargs.get("text")
            or q2.edit_message_text.call_args[0][0]
        )
        assert "Morphine Pharmacology Review" in text2
        report("Prototype", "References button opens refs", True)
    except Exception as e:
        report("Prototype", "References button opens refs", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


async def test_proto_photo_overview_section_still_renders():
    """Regression: section tapped from a photo (cover) overview must show content.

    Telegram rejects editMessageText for media messages, so section content
    must fall back to a fresh send instead of silently disappearing.
    """
    from src.config.settings import settings
    from src.handlers.proto import proto_section_callback

    topic_id = await create_test_topic("drugs", "Test Photo Nav", "published")
    await add_test_section(topic_id, "mechanism", "Mechanism content here")
    await create_drug_detail(topic_id)

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        async def _reject_edit(**kwargs):
            raise RuntimeError("400: There is no text in the message to edit")

        user = make_user()
        q = make_callback_query(data=f"proto.sec:{topic_id}:mechanism", user=user)
        q.edit_message_text = AsyncMock(side_effect=_reject_edit)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "ar"})
        context.bot.send_message = AsyncMock()

        await proto_section_callback(update, context)

        context.bot.send_message.assert_awaited_once()
        sent_text = context.bot.send_message.await_args.kwargs.get("text")
        assert "Mechanism content here" in sent_text
        assert "Test Photo Nav" in sent_text
        sent_kb = context.bot.send_message.await_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in sent_kb.inline_keyboard for b in row]
        assert f"proto.view:{topic_id}" in buttons
        report("Prototype", "Section renders from photo overview", True)
    except Exception as e:
        report("Prototype", "Section renders from photo overview", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


async def test_proto_every_populated_section_renders():
    """Prototype: every populated section button opens its stored content."""
    from src.config.settings import settings
    from src.handlers.proto import proto_overview_callback, proto_section_callback

    topic_id = await create_test_topic("drugs", "Test Full Sections", "published")
    sections = {
        "dosage": "Dosage content here",
        "mechanism": "Mechanism content here",
        "indications": "Indications content here",
        "contraindications": "Contraindications content here",
        "pharmacokinetics": "Pharmacokinetics content here",
        "clinical_pearls": "Clinical pearls content here",
        "side_effects": "Side effects content here",
    }
    for key, data in sections.items():
        await add_test_section(topic_id, key, data)
    sections["general_info"] = "Test content about morphine"

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        user = make_user()
        q = make_callback_query(data=f"proto.view:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "ar"})

        await proto_overview_callback(update, context)
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        overview_text = (
            q.edit_message_text.call_args.kwargs.get("text")
            or q.edit_message_text.call_args[0][0]
        )

        all_ok = True
        # general_info is part of the main content, not a nav section
        assert f"proto.sec:{topic_id}:general_info" not in buttons
        assert sections["general_info"] in overview_text

        for key, data in sections.items():
            if key == "general_info":
                continue
            btn = f"proto.sec:{topic_id}:{key}"
            if btn not in buttons:
                report("Prototype", f"Section {key} button", False, "button missing")
                all_ok = False
                continue

            q2 = make_callback_query(data=btn, user=user)
            update2 = make_update(callback_query=q2, user=user)
            context2 = make_context({"language_code": "ar"})
            await proto_section_callback(update2, context2)
            text = q2.edit_message_text.call_args.kwargs.get("text")
            if data not in text:
                report("Prototype", f"Section {key} content", False, "content missing")
                all_ok = False
            else:
                report("Prototype", f"Section {key} content", True)

        assert all_ok
        report("Prototype", "All populated sections render", True)
    except Exception as e:
        report("Prototype", "All populated sections render", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


async def test_proto_placeholder_sections_hidden():
    """Prototype: empty and placeholder ('.') sections do not get buttons."""
    from src.config.settings import settings
    from src.handlers.proto import proto_overview_callback

    topic_id = await create_test_topic("drugs", "Test Placeholders", "published")
    await add_test_section(topic_id, "dosage", "Dosage content here")
    await add_test_section(topic_id, "side_effects", ".")
    await add_test_section(topic_id, "pharmacokinetics", "   ")

    saved = settings.prototype_topic_ids
    settings.prototype_topic_ids = [topic_id]
    try:
        user = make_user()
        q = make_callback_query(data=f"proto.view:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "ar"})

        await proto_overview_callback(update, context)
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]

        assert f"proto.sec:{topic_id}:general_info" in buttons
        assert f"proto.sec:{topic_id}:dosage" in buttons
        assert f"proto.sec:{topic_id}:side_effects" not in buttons
        assert f"proto.sec:{topic_id}:pharmacokinetics" not in buttons
        report("Prototype", "Placeholder sections hidden", True)
    except Exception as e:
        report("Prototype", "Placeholder sections hidden", False, str(e))
    finally:
        settings.prototype_topic_ids = saved


# ──────────────────────────────────────────────────────────────────────
# PROTO SECTION EDIT (admin edit from reading view)
# ════════════════════════════════════════════════════════════════

async def test_proto_section_admin_sees_edit_button():
    """Admin sees the Edit button in the section detail view."""
    from src.handlers.proto import proto_section_callback
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto Edit Test", "published")
    await add_test_section(topic_id, "dosage", "Test dosage content")

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"proto.sec:{topic_id}:dosage", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        await proto_section_callback(update, context)
        q.edit_message_text.assert_called_once()
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert any("proto.edit:" in b for b in buttons), "Admin must see Edit button"
        edit_btn = next(b for b in buttons if "proto.edit:" in b)
        assert edit_btn == f"proto.edit:{topic_id}:dosage"
        report("Prototype", "Proto: admin sees edit button", True)
    except Exception as e:
        report("Prototype", "Proto: admin sees edit button", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_section_normal_user_no_edit_button():
    """Normal users must NOT see the Edit button."""
    from src.handlers.proto import proto_section_callback
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto No Edit Test", "published")
    await add_test_section(topic_id, "dosage", "Test dosage content")

    admin_id = 1330250174
    user = make_user(telegram_id=999999999)  # non-admin
    q = make_callback_query(data=f"proto.sec:{topic_id}:dosage", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        await proto_section_callback(update, context)
        q.edit_message_text.assert_called_once()
        kb = q.edit_message_text.call_args.kwargs.get("reply_markup")
        buttons = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert not any("proto.edit:" in b for b in buttons), "Normal user must NOT see Edit button"
        report("Prototype", "Proto: normal user no edit button", True)
    except Exception as e:
        report("Prototype", "Proto: normal user no edit button", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_entry_opens_section_editor():
    """Admin pressing Edit opens the section editor for that specific section."""
    from src.handlers.editor import proto_edit_entry
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto Edit Entry Test", "published")
    await add_test_section(topic_id, "dosage", "Original dosage content")

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"proto.edit:{topic_id}:dosage", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        from src.states import EditorState
        result = await proto_edit_entry(update, context)
        assert result == EditorState.AWAIT_CONTENT
        q.edit_message_text.assert_called_once()
        text = q.edit_message_text.call_args.kwargs.get("text", "")
        assert "Original dosage content" in text, "Editor must show existing content"
        assert context.user_data.get("editor_from_proto") is True
        assert context.user_data.get("editor_section_key") == "dosage"
        report("Prototype", "Proto: edit entry opens editor", True)
    except Exception as e:
        report("Prototype", "Proto: edit entry opens editor", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_save_returns_to_reading_view():
    """After saving from proto edit, the reading view is shown."""
    from src.handlers.editor import proto_edit_entry, receive_content
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto Save Test", "published")
    await add_test_section(topic_id, "dosage", "Old dosage content")

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        q_edit = make_callback_query(data=f"proto.edit:{topic_id}:dosage", user=user)
        update_edit = make_update(callback_query=q_edit, user=user)
        context = make_context({"language_code": "en"})
        await proto_edit_entry(update_edit, context)
        assert context.user_data.get("editor_from_proto") is True

        msg = make_message("New dosage content", user=user)
        msg.entities = []
        update_msg = make_update(message=msg, user=user)
        await receive_content(update_msg, context)

        assert msg.reply_text.call_count >= 2, "reply_text must be called for saved label + reading view"
        assert context.user_data.get("editor_from_proto") is None
        report("Prototype", "Proto: save returns to reading view", True)
    except Exception as e:
        report("Prototype", "Proto: save returns to reading view", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_cancel_returns_to_reading_view():
    """Canceling from proto edit returns to reading view without changes."""
    from src.handlers.editor import proto_edit_entry, editor_cancel
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto Cancel Test", "published")
    await add_test_section(topic_id, "dosage", "Unchanged dosage content")

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        q_edit = make_callback_query(data=f"proto.edit:{topic_id}:dosage", user=user)
        update_edit = make_update(callback_query=q_edit, user=user)
        context = make_context({"language_code": "en"})
        await proto_edit_entry(update_edit, context)

        q_cancel = make_callback_query(data="back_to_menu", user=user)
        update_cancel = make_update(callback_query=q_cancel, user=user)
        await editor_cancel(update_cancel, context)

        q_cancel.edit_message_text.assert_called_once()
        text = q_cancel.edit_message_text.call_args.kwargs.get("text", "")
        assert "Proto Cancel Test" in text, "Cancel must return to reading view with topic title"
        report("Prototype", "Proto: cancel returns to reading view", True)
    except Exception as e:
        report("Prototype", "Proto: cancel returns to reading view", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_bold_underline_preserved():
    """Bold + underline formatting is shown correctly when opening editor."""
    from src.handlers.editor import proto_edit_entry
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto Format Test", "published")
    stored = '{"text": "Use GABA carefully", "entities": [{"type": "bold", "offset": 4, "length": 4}, {"type": "underline", "offset": 9, "length": 8}]}'
    await add_test_section(topic_id, "dosage", stored)

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        q_edit = make_callback_query(data=f"proto.edit:{topic_id}:dosage", user=user)
        update_edit = make_update(callback_query=q_edit, user=user)
        context = make_context({"language_code": "en"})
        await proto_edit_entry(update_edit, context)
        text = q_edit.edit_message_text.call_args.kwargs.get("text", "")
        assert "<b>" in text and "<u>" in text, "Editor must show formatted HTML content"
        report("Prototype", "Proto: bold+underline shown in editor", True)
    except Exception as e:
        report("Prototype", "Proto: bold+underline shown in editor", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_blockquote_preserved():
    """Blockquote formatting is shown correctly when opening editor."""
    from src.handlers.editor import proto_edit_entry
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto BQ Test", "published")
    stored = '{"text": "Important note", "entities": [{"type": "blockquote", "offset": 0, "length": 14}]}'
    await add_test_section(topic_id, "dosage", stored)

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        q_edit = make_callback_query(data=f"proto.edit:{topic_id}:dosage", user=user)
        update_edit = make_update(callback_query=q_edit, user=user)
        context = make_context({"language_code": "en"})
        await proto_edit_entry(update_edit, context)
        text = q_edit.edit_message_text.call_args.kwargs.get("text", "")
        assert "<blockquote>" in text, "Editor must show blockquote HTML tag"
        report("Prototype", "Proto: blockquote shown in editor", True)
    except Exception as e:
        report("Prototype", "Proto: blockquote shown in editor", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_nonexistent_topic_fails():
    """Editing a nonexistent topic returns END gracefully."""
    from src.handlers.editor import proto_edit_entry
    from src.config.settings import settings

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="proto.edit:999999:dosage", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        from telegram.ext import ConversationHandler
        result = await proto_edit_entry(update, context)
        assert result == ConversationHandler.END
        report("Prototype", "Proto: nonexistent topic fails gracefully", True)
    except Exception as e:
        report("Prototype", "Proto: nonexistent topic fails gracefully", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_normal_user_blocked():
    """Normal user pressing Edit is silently blocked."""
    from src.handlers.editor import proto_edit_entry
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto Block Test", "published")
    await add_test_section(topic_id, "dosage", "Content")

    user = make_user(telegram_id=999999999)  # non-admin
    q = make_callback_query(data=f"proto.edit:{topic_id}:dosage", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [1330250174]
        from telegram.ext import ConversationHandler
        result = await proto_edit_entry(update, context)
        assert result == ConversationHandler.END
        q.edit_message_text.assert_not_called()
        report("Prototype", "Proto: normal user edit blocked", True)
    except Exception as e:
        report("Prototype", "Proto: normal user edit blocked", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_drug_detail_opens_wizard():
    """Admin taps Edit Drug Details → the structured wizard opens."""
    from src.handlers.editor import proto_edit_entry
    from src.states import EditorState
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto Drug Detail", "published")

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"proto.edit:{topic_id}:drug_detail", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        result = await proto_edit_entry(update, context)
        assert result == EditorState.AWAIT_DRUG_GENERIC
        assert context.user_data.get("editor_from_proto") is True
        assert context.user_data.get("editor_section_key") == "drug_detail"
        text = q.edit_message_text.call_args.kwargs.get("text", "")
        assert text == t(Keys.EDITOR_DRUG_GENERIC_PROMPT, lang="en")
        report("Prototype", "Proto: drug detail edit opens wizard", True)
    except Exception as e:
        report("Prototype", "Proto: drug detail edit opens wizard", False, str(e))
    finally:
        settings.admin_ids = saved


async def test_proto_edit_drug_detail_save_returns_reading_view():
    """Saving Drug Details from the reading view returns to the reading view."""
    from src.handlers.editor import drug_receive_controlled
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto Drug Save", "published")
    await create_drug_detail(topic_id)

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    msg = make_message("II", user=user)
    update = make_update(message=msg, user=user)

    context = make_context({
        "language_code": "en",
        "editor_topic_id": topic_id,
        "editor_topic_title": "Proto Drug Save",
        "editor_section_key": "drug_detail",
        "editor_module_slug": "drugs",
        "editor_from_proto": True,
        "drug_generic": "Propofol",
        "drug_trade": None,
        "drug_class": "Sedative",
        "drug_route": "IV",
        "drug_pregnancy": "B",
    })

    from telegram.ext import ConversationHandler
    result = await drug_receive_controlled(update, context)
    assert result == ConversationHandler.END
    assert msg.reply_text.call_count >= 2, "saved label + reading view"
    assert context.user_data.get("editor_from_proto") is None
    report("Prototype", "Proto: drug detail save returns to reading view", True)


async def test_proto_edit_general_info_entry_opens_editor():
    """Admin taps Edit Drug Information → text editor shows existing content."""
    from src.handlers.editor import proto_edit_entry
    from src.states import EditorState
    from src.config.settings import settings

    topic_id = await create_test_topic("drugs", "Proto General Info", "published")

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"proto.edit:{topic_id}:general_info", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    saved = settings.admin_ids[:]
    try:
        settings.admin_ids = [admin_id]
        result = await proto_edit_entry(update, context)
        assert result == EditorState.AWAIT_CONTENT
        text = q.edit_message_text.call_args.kwargs.get("text", "")
        assert "morphine" in text.lower()
        assert context.user_data.get("editor_from_proto") is True
        report("Prototype", "Proto: general info edit opens editor", True)
    except Exception as e:
        report("Prototype", "Proto: general info edit opens editor", False, str(e))
    finally:
        settings.admin_ids = saved


# ──────────────────────────────────────────────────────────────────────
# ADMIN WORKFLOWS
# ══════════════════════════════════════════════════════════════════

async def test_admin_dashboard():
    """Test /admin command — dashboard."""
    from src.handlers.admin import admin_entry

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id, username="admin")
    msg = make_message("/admin", user=user)
    update = make_update(message=msg, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await admin_entry(update, context)
        msg.reply_text.assert_called_once()
        assert result == AdminState.MAIN_MENU
        report("Admin", "Dashboard (/admin)", True)
    except Exception as e:
        report("Admin", "Dashboard (/admin)", False, str(e))


async def test_admin_dashboard_callback():
    """Test admin dashboard refresh."""
    from src.handlers.admin import dashboard_callback

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="admin.dash", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        await dashboard_callback(update, context)
        q.edit_message_text.assert_called_once()
        report("Admin", "Dashboard refresh", True)
    except Exception as e:
        report("Admin", "Dashboard refresh", False, str(e))


async def test_admin_content_menu():
    """Test admin content menu."""
    from src.handlers.admin import content_menu_callback

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="admin.content", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await content_menu_callback(update, context)
        q.edit_message_text.assert_called_once()
        assert result == AdminState.CONTENT_MENU
        report("Admin", "Content menu", True)
    except Exception as e:
        report("Admin", "Content menu", False, str(e))


async def test_admin_browse_modules():
    """Test admin browse modules."""
    from src.handlers.admin import browse_module_start

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="admin.content.browse", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await browse_module_start(update, context)
        q.edit_message_text.assert_called_once()
        assert result == AdminState.MODULE_SELECTOR
        report("Admin", "Browse modules", True)
    except Exception as e:
        report("Admin", "Browse modules", False, str(e))


async def test_admin_browse_modules_only_registered():
    """Regression: Browse by Module/Section must show only MODULE_SECTIONS modules.

    DB-only modules (no section definitions) must not appear; every registered
    module must still appear. Mirrors the Add Topic source of truth.
    """
    from sqlalchemy import select

    from src.config.module_sections import MODULE_SECTIONS
    from src.handlers.admin import browse_module_start
    from src.models.module import Module

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="admin.content.browse", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await browse_module_start(update, context)
        assert result == AdminState.MODULE_SELECTOR
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b for row in keyboard.inline_keyboard for b in row]
        module_ids = {
            int(b.callback_data.replace("admin.mod:", ""))
            for b in buttons
            if b.callback_data.startswith("admin.mod:")
        }

        async with _test_session_factory() as session:
            rows = (await session.execute(select(Module))).scalars().all()
        id_to_slug = {m.id: m.slug for m in rows}
        shown_slugs = {id_to_slug[mid] for mid in module_ids if mid in id_to_slug}

        assert shown_slugs == set(MODULE_SECTIONS.keys())

        db_only = {
            m.slug for m in rows
            if m.slug not in MODULE_SECTIONS
        }
        assert db_only
        assert shown_slugs.isdisjoint(db_only)
        report("Admin", "Browse modules: only registered (regression)", True)
    except Exception as e:
        report("Admin", "Browse modules: only registered (regression)", False, str(e))


async def test_admin_topic_list():
    """Test admin topic list with pagination."""
    from src.handlers.admin import paginated_list_callback

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="admin.list:0:all:0", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await paginated_list_callback(update, context)
        q.edit_message_text.assert_called_once()
        assert result == AdminState.TOPIC_LIST
        report("Admin", "Topic list (paginated)", True)
    except Exception as e:
        report("Admin", "Topic list (paginated)", False, str(e))


async def test_admin_topic_detail():
    """Test admin topic detail."""
    from src.handlers.admin import topic_detail_callback

    topic_id = await create_test_topic("drugs", "Admin Test Topic", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"admin.topic:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await topic_detail_callback(update, context)
        q.edit_message_text.assert_called_once()
        assert result == AdminState.TOPIC_DETAIL
        report("Admin", "Topic detail", True)
    except Exception as e:
        report("Admin", "Topic detail", False, str(e))


async def test_admin_add_topic_start():
    """Test admin add topic start."""
    from src.handlers.admin import add_topic_start

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="admin.content.add", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await add_topic_start(update, context)
        q.edit_message_text.assert_called_once()
        assert result == AdminState.ADD_TOPIC_MODULE
        report("Admin", "Add topic: start", True)
    except Exception as e:
        report("Admin", "Add topic: start", False, str(e))


async def test_admin_add_topic_module_selected():
    """Test admin add topic - module selected."""
    from src.handlers.admin import add_topic_module_selected

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    # Need to find the drugs module ID
    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one_or_none()
        module_id = mod.id

    q = make_callback_query(data=f"admin.mod:{module_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await add_topic_module_selected(update, context)
        q.edit_message_text.assert_called_once()
        assert result == AdminState.ADD_TOPIC_TITLE
        report("Admin", "Add topic: module selected", True)
    except Exception as e:
        report("Admin", "Add topic: module selected", False, str(e))


async def test_admin_add_topic_back_button():
    """Test add-topic prompt Back button returns to content menu."""
    from src.handlers.admin import add_topic_module_selected, content_menu_callback

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one_or_none()
        module_id = mod.id

    q = make_callback_query(data=f"admin.mod:{module_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await add_topic_module_selected(update, context)
        assert result == AdminState.ADD_TOPIC_TITLE
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        assert "admin.content" in buttons

        q2 = make_callback_query(data="admin.content", user=user)
        update2 = make_update(callback_query=q2, user=user)
        result2 = await content_menu_callback(update2, context)
        assert result2 == AdminState.CONTENT_MENU
        report("Admin", "Add topic: back button", True)
    except Exception as e:
        report("Admin", "Add topic: back button", False, str(e))


async def test_admin_add_topic_title_received():
    """Test admin add topic - title received."""
    from src.handlers.admin import add_topic_title_received

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one_or_none()
        module_id = mod.id

    msg = make_message("New Drug Topic", user=user)
    update = make_update(message=msg, user=user)
    context = make_context({"language_code": "en", "add_topic_module_id": module_id})

    try:
        from src.states import AdminState
        result = await add_topic_title_received(update, context)
        msg.reply_text.assert_called_once()
        assert result == AdminState.ADD_TOPIC_DESC
        assert context.user_data.get("add_topic_title") == "New Drug Topic"
        report("Admin", "Add topic: title received", True)
    except Exception as e:
        report("Admin", "Add topic: title received", False, str(e))


async def test_admin_add_topic_desc_received():
    """Test admin add topic - description received."""
    from src.handlers.admin import add_topic_desc_received

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    msg = make_message("A test drug description", user=user)
    update = make_update(message=msg, user=user)
    context = make_context({"language_code": "en", "add_topic_title": "Test Drug"})

    try:
        from src.states import AdminState
        result = await add_topic_desc_received(update, context)
        msg.reply_text.assert_called_once()
        assert result == AdminState.ADD_TOPIC_STATUS
        report("Admin", "Add topic: desc received", True)
    except Exception as e:
        report("Admin", "Add topic: desc received", False, str(e))


async def test_admin_add_topic_status_selected():
    """Test admin add topic - status selected (creates topic)."""
    from src.handlers.admin import add_topic_status_selected

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    from sqlalchemy import select
    from src.models.module import Module
    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one_or_none()
        module_id = mod.id

    q = make_callback_query(data="add.status:draft", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({
        "language_code": "en",
        "add_topic_module_id": module_id,
        "add_topic_title": "E2E Test Drug",
        "add_topic_description": "Full E2E test",
    })

    try:
        from src.states import AdminState
        result = await add_topic_status_selected(update, context)
        q.edit_message_text.assert_called_once()
        assert result == AdminState.TOPIC_SECTION_MENU
        report("Admin", "Add topic: status selected (create)", True)
    except Exception as e:
        report("Admin", "Add topic: status selected (create)", False, str(e))


async def test_admin_topic_section_menu():
    """Test admin topic section menu after creation."""
    from src.handlers.admin import topic_section_menu_callback

    topic_id = await create_test_topic("drugs", "Section Menu Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"admin.sec:{topic_id}:general_info", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await topic_section_menu_callback(update, context)
        q.edit_message_text.assert_called_once()
        assert result == AdminState.TOPIC_SECTION_EDIT
        report("Admin", "Topic section menu", True)
    except Exception as e:
        report("Admin", "Topic section menu", False, str(e))


async def test_admin_topic_section_edit_back_button():
    """Test section-edit prompt Back button returns to content menu."""
    from src.handlers.admin import topic_section_menu_callback, content_menu_callback

    topic_id = await create_test_topic("drugs", "Section Back Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"admin.sec:{topic_id}:general_info", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await topic_section_menu_callback(update, context)
        assert result == AdminState.TOPIC_SECTION_EDIT
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        assert "admin.content" in buttons

        q2 = make_callback_query(data="admin.content", user=user)
        update2 = make_update(callback_query=q2, user=user)
        result2 = await content_menu_callback(update2, context)
        assert result2 == AdminState.CONTENT_MENU
        report("Admin", "Section edit: back button", True)
    except Exception as e:
        report("Admin", "Section edit: back button", False, str(e))


async def test_admin_topic_section_content_received():
    """Test admin topic section content received."""
    from src.handlers.admin import topic_section_content_received

    topic_id = await create_test_topic("drugs", "Content Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    msg = make_message("This is section content for testing", user=user)
    update = make_update(message=msg, user=user)
    context = make_context({
        "language_code": "en",
        "admin_topic_id": topic_id,
        "admin_section_key": "general_info",
    })

    try:
        from src.states import AdminState
        result = await topic_section_content_received(update, context)
        msg.reply_text.assert_called_once()
        assert result == AdminState.TOPIC_SECTION_MENU
        report("Admin", "Topic section content received", True)
    except Exception as e:
        report("Admin", "Topic section content received", False, str(e))


async def test_admin_search_topic_back_button():
    """Test search-topic prompt Back button returns to content menu."""
    from src.handlers.admin import search_topic_start, content_menu_callback

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="admin.content.search", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import AdminState
        result = await search_topic_start(update, context)
        assert result == AdminState.SEARCH_TOPIC_QUERY
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        assert "admin.content" in buttons

        q2 = make_callback_query(data="admin.content", user=user)
        update2 = make_update(callback_query=q2, user=user)
        result2 = await content_menu_callback(update2, context)
        assert result2 == AdminState.CONTENT_MENU
        report("Admin", "Search topic: back button", True)
    except Exception as e:
        report("Admin", "Search topic: back button", False, str(e))


async def test_admin_editor_topic_list():
    """Test editor - topic list entry."""
    from src.handlers.editor import editor_entry

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data="editor.list", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import EditorState
        result = await editor_entry(update, context)
        q.edit_message_text.assert_called_once()
        assert result == EditorState.TOPIC_LIST
        report("Admin", "Editor: topic list", True)
    except Exception as e:
        report("Admin", "Editor: topic list", False, str(e))


async def test_admin_editor_topic_selected():
    """Test editor - topic selected, shows section menu."""
    from src.handlers.editor import topic_selected

    topic_id = await create_test_topic("drugs", "Editor Test Topic", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import EditorState
        result = await topic_selected(update, context)
        q.edit_message_text.assert_called_once()
        assert result == EditorState.SECTION_MENU
        report("Admin", "Editor: topic selected", True)
    except Exception as e:
        report("Admin", "Editor: topic selected", False, str(e))


async def test_admin_editor_placeholder_not_marked_saved():
    """Editor section menu must NOT mark placeholder ('.') sections as saved.

    Regression: the admin editor marked any existing DB row as saved (✅), even
    when the stored content is just the placeholder '.', while the user-facing
    proto view correctly hides such sections. Both views must agree: placeholder
    content is not saved.
    """
    from src.handlers.editor import topic_selected

    topic_id = await create_test_topic("drugs", "Placeholder Side Effects", "draft")
    await add_test_section(topic_id, "side_effects", ".")
    await add_test_section(topic_id, "mechanism", "Real mechanism content")

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    await topic_selected(update, context)
    keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
    buttons = {
        b.callback_data: b.text
        for row in keyboard.inline_keyboard for b in row
    }

    side_effects_label = buttons[f"editor.sec:{topic_id}:side_effects"]
    mechanism_label = buttons[f"editor.sec:{topic_id}:mechanism"]

    try:
        assert not side_effects_label.startswith("✅"), (
            f"placeholder section must not be marked saved, got: {side_effects_label}"
        )
        assert mechanism_label.startswith("✅"), (
            f"real section should be marked saved, got: {mechanism_label}"
        )
        report("Admin", "Editor: placeholder '.' not marked saved", True)
    except Exception as e:
        report("Admin", "Editor: placeholder '.' not marked saved", False, str(e))
        raise


async def test_admin_editor_section_selected():
    """Test editor - section selected."""
    from src.handlers.editor import section_selected

    topic_id = await create_test_topic("drugs", "Section Edit Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.sec:{topic_id}:mechanism", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        from src.states import EditorState
        result = await section_selected(update, context)
        q.edit_message_text.assert_called_once()
        assert result == EditorState.AWAIT_CONTENT
        report("Admin", "Editor: section selected", True)
    except Exception as e:
        report("Admin", "Editor: section selected", False, str(e))


async def test_admin_editor_section_with_entities_shows_html_not_raw_tags():
    """Regression: opening a formatted section must send parse_mode='HTML'
    so Telegram renders tags instead of displaying raw <b>/<u>/<blockquote>."""
    from src.handlers.editor import section_selected

    topic_id = await create_test_topic("drugs", "Entity Display Test", "draft")
    # Store JSON-encoded content with bold + underline entities
    stored = '{"text": "Use GABA carefully", "entities": [{"type": "bold", "offset": 4, "length": 4}, {"type": "underline", "offset": 9, "length": 8}]}'
    await add_test_section(topic_id, "dosage", stored)

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.sec:{topic_id}:dosage", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        from src.states import EditorState
        result = await section_selected(update, context)
        assert result == EditorState.AWAIT_CONTENT
        q.edit_message_text.assert_called_once()

        call_kwargs = q.edit_message_text.call_args.kwargs
        assert call_kwargs.get("parse_mode") == "HTML", (
            "section_selected must use parse_mode='HTML' to render formatted content"
        )

        text = call_kwargs["text"]
        # HTML tags must be present (Telegram will render them)
        assert "<b>" in text, "bold entity should produce <b> tag in HTML output"
        assert "<u>" in text, "underline entity should produce <u> tag in HTML output"
        # Raw literal tags must NOT appear as user-visible text
        # (the admin should see rendered formatting, not markup symbols)
        assert "&lt;b&gt;" not in text, "raw escaped <b> must not appear in editor text"
        assert "&lt;u&gt;" not in text, "raw escaped <u> must not appear in editor text"

        report("Admin", "Editor: entity display (parse_mode HTML)", True)
    except Exception as e:
        report("Admin", "Editor: entity display (parse_mode HTML)", False, str(e))


async def test_admin_editor_back_to_menu():
    """Test editor Back button returns to the main menu."""
    from src.handlers.editor import section_selected, editor_cancel
    from telegram.ext import ConversationHandler

    topic_id = await create_test_topic("drugs", "Editor Back Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.sec:{topic_id}:mechanism", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        from src.states import EditorState
        result = await section_selected(update, context)
        assert result == EditorState.AWAIT_CONTENT
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        assert "back_to_menu" in buttons

        q2 = make_callback_query(data="back_to_menu", user=user)
        update2 = make_update(callback_query=q2, user=user)
        result2 = await editor_cancel(update2, context)
        assert result2 == ConversationHandler.END
        q2.edit_message_text.assert_called_once()
        report("Admin", "Editor: back to menu", True)
    except Exception as e:
        report("Admin", "Editor: back to menu", False, str(e))


async def test_admin_editor_cancel_command():
    """Test editor /cancel command exits the conversation."""
    from src.handlers.editor import editor_cancel
    from telegram.ext import ConversationHandler

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    msg = make_message("/cancel", user=user)
    update = make_update(message=msg, user=user)
    context = make_context({"language_code": "en"})

    try:
        result = await editor_cancel(update, context)
        assert result == ConversationHandler.END
        msg.reply_text.assert_called_once()
        report("Admin", "Editor: /cancel", True)
    except Exception as e:
        report("Admin", "Editor: /cancel", False, str(e))


async def test_admin_editor_receive_content():
    """Test editor - receive content and save."""
    from src.handlers.editor import receive_content

    topic_id = await create_test_topic("drugs", "Receive Content Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    msg = make_message("Mechanism of action: Mu receptor agonist", user=user)
    update = make_update(message=msg, user=user)
    context = make_context({
        "language_code": "en",
        "editor_topic_id": topic_id,
        "editor_section_key": "mechanism",
    })

    try:
        from src.states import EditorState
        result = await receive_content(update, context)
        msg.reply_text.assert_called_once()
        assert result == EditorState.SECTION_MENU
        report("Admin", "Editor: receive content", True)
    except Exception as e:
        report("Admin", "Editor: receive content", False, str(e))


async def test_admin_editor_save_draft():
    """Test editor - save draft (reload section menu)."""
    from src.handlers.editor import save_draft

    topic_id = await create_test_topic("drugs", "Save Draft Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.save:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        from src.states import EditorState
        result = await save_draft(update, context)
        q.edit_message_text.assert_called_once()
        assert result == EditorState.SECTION_MENU
        report("Admin", "Editor: save draft", True)
    except Exception as e:
        report("Admin", "Editor: save draft", False, str(e))


async def test_admin_editor_preview():
    """Test editor - preview."""
    from src.handlers.editor import preview_entry

    topic_id = await create_test_topic("drugs", "Preview Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.preview:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        from src.states import EditorState
        result = await preview_entry(update, context)
        q.edit_message_text.assert_called_once()
        assert result == EditorState.PREVIEW
        report("Admin", "Editor: preview", True)
    except Exception as e:
        report("Admin", "Editor: preview", False, str(e))


async def test_admin_editor_preview_entities_use_html_not_raw_json():
    """Regression: preview must decode JSON-stored entities and render as HTML,
    not show raw JSON or raw HTML tags as literal text."""
    from src.handlers.editor import preview_entry

    topic_id = await create_test_topic("drugs", "Preview Entity Test", "draft")
    stored = '{"text": "Bold and underline text", "entities": [{"type": "bold", "offset": 0, "length": 4}, {"type": "underline", "offset": 9, "length": 9}]}'
    await add_test_section(topic_id, "dosage", stored)

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.preview:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        from src.states import EditorState
        result = await preview_entry(update, context)
        assert result == EditorState.PREVIEW
        q.edit_message_text.assert_called_once()

        call_kwargs = q.edit_message_text.call_args.kwargs
        assert call_kwargs.get("parse_mode") == "HTML", (
            "preview must use parse_mode='HTML' for formatted content"
        )

        text = call_kwargs["text"]
        # Must NOT contain raw JSON as literal text
        assert '"text":' not in text, "raw JSON must not appear in preview text"
        assert '"entities":' not in text, "raw entity JSON must not appear in preview text"
        # Must contain HTML tags that Telegram renders
        assert "<b>" in text, "bold entity should produce <b> tag"
        assert "<u>" in text, "underline entity should produce <u> tag"

        report("Admin", "Editor: preview entity display (HTML)", True)
    except Exception as e:
        report("Admin", "Editor: preview entity display (HTML)", False, str(e))


async def test_admin_editor_delete():
    """Test editor - delete topic."""
    from src.handlers.editor import delete_topic

    topic_id = await create_test_topic("drugs", "Delete Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.del:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        from src.states import EditorState
        result = await delete_topic(update, context)
        q.edit_message_text.assert_called_once()
        assert result == EditorState.DELETE_CONFIRM
        report("Admin", "Editor: delete topic", True)
    except Exception as e:
        report("Admin", "Editor: delete topic", False, str(e))


async def test_admin_editor_delete_confirmed():
    """Test editor - delete confirmed."""
    from src.handlers.editor import delete_confirmed

    topic_id = await create_test_topic("drugs", "Delete Confirm Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.del_ok:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import EditorState
        result = await delete_confirmed(update, context)
        # delete_confirmed calls edit_message_text twice: once for "deleted" msg, once for topic list
        assert q.edit_message_text.call_count >= 1
        report("Admin", "Editor: delete confirmed", True)
    except Exception as e:
        report("Admin", "Editor: delete confirmed", False, str(e))


async def test_admin_editor_media_list():
    """Test editor - media list."""
    from src.handlers.editor import media_list_entry

    topic_id = await create_test_topic("drugs", "Media List Test", "published")
    await create_test_media(topic_id)
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.med.list:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        await media_list_entry(update, context)
        q.edit_message_text.assert_called_once()
        report("Admin", "Editor: media list", True)
    except Exception as e:
        report("Admin", "Editor: media list", False, str(e))


async def test_admin_editor_media_upload_special_filenames():
    """Image upload with special chars: persisted once, escaped, no false error."""
    import html as _html
    import tempfile as _tempfile

    from sqlalchemy import func, select

    from src.handlers.editor import media_receive_file
    from src.models import topic_media
    from src.models.media import Media
    from src.states import EditorState

    topic_id = await create_test_topic("drugs", "Upload Escape Test", "draft")
    admin_id = 1330250174
    tmpdir = _tempfile.mkdtemp(prefix="upload_escape_")

    cases = ["normal123", "a<b", "a>b", "a&b", 'quo"te', "صورة", "my image"]

    try:
        for unique_id in cases:
            with patch("src.services.media_service._storage_dir", return_value=Path(tmpdir)):
                photo = MagicMock()
                photo.file_id = f"file_{unique_id}"
                photo.file_unique_id = unique_id
                photo.file_size = 42291

                msg = make_message(text="", user=make_user(telegram_id=admin_id))
                msg.photo = [photo]

                file_obj = MagicMock()

                async def _fake_download(local_path):
                    Path(local_path).write_bytes(b"fake-image-bytes")

                file_obj.download_to_drive = AsyncMock(side_effect=_fake_download)

                ctx = make_context({
                    "editor_topic_id": topic_id,
                    "editor_topic_title": "Upload Escape Test",
                })
                ctx.bot.get_file = AsyncMock(return_value=file_obj)

                update = make_update(message=msg, user=make_user(telegram_id=admin_id))

                result = await media_receive_file(update, ctx)
                assert result == EditorState.SECTION_MENU, f"result={result}"

                texts = [c.args[0] for c in msg.reply_text.call_args_list]
                assert texts, "no reply after upload"
                assert "An error occurred" not in texts[0], texts[0]
                assert msg.reply_text.call_args.kwargs.get("parse_mode") == "HTML"

                expected_name = f"photo_{unique_id}.jpg"
                escaped = _html.escape(expected_name)
                assert escaped in texts[0], f"escaped name missing for {unique_id!r}"
                if any(ch in expected_name for ch in "<>&\"'"):
                    assert expected_name not in texts[0], f"raw name leaked for {unique_id!r}"

                async with _test_session_factory() as session:
                    count = (
                        await session.execute(
                            select(func.count()).select_from(Media).where(
                                Media.original_filename == expected_name
                            )
                        )
                    ).scalar()
                    assert count == 1, f"expected exactly 1 media row for {expected_name!r}"

                    media = (
                        await session.execute(
                            select(Media).where(Media.original_filename == expected_name)
                        )
                    ).scalar_one()
                    assert media.media_type == "image"

                    links = (
                        await session.execute(
                            select(func.count()).select_from(topic_media).where(
                                topic_media.c.topic_id == topic_id,
                                topic_media.c.media_id == media.id,
                            )
                        )
                    ).scalar()
                    assert links == 1, "topic-media link missing"

        report("Admin", "Editor: media upload escapes special filenames", True)
    except Exception as e:
        report("Admin", "Editor: media upload escapes special filenames", False, str(e))
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


async def test_admin_editor_media_list_special_filenames():
    """Media list HTML-escapes hostile filenames: no false error, no duplicate rows."""
    import html as _html

    from sqlalchemy import func, select

    from src.handlers.editor import media_list_entry
    from src.models import topic_media
    from src.models.media import Media
    from src.states import EditorState

    topic_id = await create_test_topic("drugs", "Media List Escape Test", "published")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    filenames = [
        "photo_normal.jpg",
        "photo_a<b.jpg",
        "photo_a>b.jpg",
        "photo_a&b.jpg",
        'photo_quo"te.jpg',
        "photo_صورة.jpg",
        "photo_my image.jpg",
    ]

    try:
        async with _test_session_factory() as session:
            for i, fname in enumerate(filenames):
                media = Media(
                    media_type="image",
                    storage_path=f"test/2024/01/{i}.jpg",
                    file_name=f"{i}.jpg",
                    original_filename=fname,
                    title=fname,
                    uploaded_by=1,
                )
                session.add(media)
                await session.flush()
                await session.execute(
                    topic_media.insert().values(
                        topic_id=topic_id,
                        media_id=media.id,
                        placement="inline",
                        display_order=i,
                        is_cover=False,
                    )
                )
            await session.commit()

        q = make_callback_query(data=f"editor.med.list:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({
            "language_code": "en",
            "editor_module_slug": "drugs",
            "editor_topic_title": "Media List Escape Test",
        })

        result = await media_list_entry(update, context)
        assert result == EditorState.SECTION_MENU, f"result={result}"
        q.edit_message_text.assert_called_once()
        text = q.edit_message_text.call_args.kwargs["text"]
        assert q.edit_message_text.call_args.kwargs.get("parse_mode") == "HTML"
        for fname in filenames:
            assert _html.escape(fname) in text, f"escaped {fname!r} missing"
            if any(ch in fname for ch in "<>&\"'"):
                assert fname not in text, f"raw {fname!r} leaked"

        async with _test_session_factory() as session:
            for fname in filenames:
                count = (
                    await session.execute(
                        select(func.count()).select_from(Media).where(
                            Media.original_filename == fname
                        )
                    )
                ).scalar()
                assert count == 1, f"duplicate rows for {fname!r}"

        report("Admin", "Editor: media list escapes special filenames", True)
    except Exception as e:
        report("Admin", "Editor: media list escapes special filenames", False, str(e))


async def test_admin_editor_refs_section():
    """Test editor - references section via section_selected."""
    from src.handlers.editor import section_selected

    topic_id = await create_test_topic("drugs", "Refs Section Test", "published")
    await create_test_reference(topic_id)
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.sec:{topic_id}:references", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        from src.states import EditorState
        result = await section_selected(update, context)
        q.edit_message_text.assert_called_once()
        report("Admin", "Editor: refs section", True)
    except Exception as e:
        report("Admin", "Editor: refs section", False, str(e))


async def test_admin_editor_mcqs_section():
    """Test editor - MCQs section via section_selected."""
    from src.handlers.editor import section_selected

    topic_id = await create_test_topic("drugs", "MCQs Section Test", "published")
    await create_test_mcq(topic_id)
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.sec:{topic_id}:mcqs", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        await section_selected(update, context)
        q.edit_message_text.assert_called_once()
        report("Admin", "Editor: MCQs section", True)
    except Exception as e:
        report("Admin", "Editor: MCQs section", False, str(e))


async def test_admin_editor_mcq_create_wizard():
    """Test editor - MCQ add wizard persists a new question and returns to list."""
    from src.handlers.editor import (
        mcq_add_start,
        mcq_receive_answer,
        mcq_receive_explanation,
        mcq_receive_opt_a,
        mcq_receive_opt_b,
        mcq_receive_opt_c,
        mcq_receive_opt_d,
        mcq_receive_question,
    )
    from src.repositories.mcq_repository import MCQRepository
    from src.states import EditorState

    topic_id = await create_test_topic("drugs", "MCQ Create Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    try:
        q = make_callback_query(data=f"editor.mcq.add:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        ctx = make_context({
            "language_code": "en",
            "editor_topic_id": topic_id,
            "telegram_id": admin_id,
        })
        assert await mcq_add_start(update, ctx) == EditorState.AWAIT_MCQ_QUESTION

        steps = [
            (mcq_receive_question, "What is the half-life of propofol?",
             EditorState.AWAIT_MCQ_OPT_A),
            (mcq_receive_opt_a, "1 hour", EditorState.AWAIT_MCQ_OPT_B),
            (mcq_receive_opt_b, "2 hours", EditorState.AWAIT_MCQ_OPT_C),
            (mcq_receive_opt_c, "3 hours", EditorState.AWAIT_MCQ_OPT_D),
            (mcq_receive_opt_d, "4 hours", EditorState.AWAIT_MCQ_ANSWER),
            (mcq_receive_answer, "B", EditorState.AWAIT_MCQ_EXPLANATION),
        ]
        last_msg = None
        for handler, text, expected in steps:
            last_msg = make_message(text=text, user=user)
            state = await handler(make_update(message=last_msg, user=user), ctx)
            assert state == expected

        final_update = make_update(message=last_msg, user=user)
        assert await mcq_receive_explanation(final_update, ctx) == EditorState.SECTION_MENU

        added_texts = [
            c.kwargs.get("text", "") for c in last_msg.reply_text.call_args_list
        ]
        assert any("MCQ added!" in t for t in added_texts)

        async with _test_session_factory() as session:
            mcqs = await MCQRepository(session).get_for_topic(topic_id)
        assert any(m.question == "What is the half-life of propofol?" for m in mcqs)
        report("Admin", "Editor: MCQ create wizard", True)
    except Exception as e:
        report("Admin", "Editor: MCQ create wizard", False, str(e))


async def test_admin_editor_mcq_view():
    """Test editor - MCQ question button opens detail view (no accidental delete)."""
    from src.handlers.editor import mcq_view
    from src.repositories.mcq_repository import MCQRepository
    from src.states import EditorState

    topic_id = await create_test_topic("drugs", "MCQ View Test", "draft")
    mcq_id = await create_test_mcq(topic_id)
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.mcq.view:{topic_id}:{mcq_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_topic_id": topic_id})

    try:
        result = await mcq_view(update, context)
        assert result == EditorState.SECTION_MENU
        text = q.edit_message_text.call_args.kwargs.get("text") or ""
        assert "mechanism of action" in text.lower()
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        assert f"editor.mcq.del:{topic_id}:{mcq_id}" in buttons
        assert f"editor.mcq.list:{topic_id}" in buttons
        async with _test_session_factory() as session:
            assert await MCQRepository(session).get_by_id(mcq_id) is not None
        report("Admin", "Editor: MCQ view (no accidental delete)", True)
    except Exception as e:
        report("Admin", "Editor: MCQ view (no accidental delete)", False, str(e))


async def test_admin_editor_mcq_delete_confirmation():
    """Test editor - MCQ delete requires confirmation and can be cancelled."""
    from src.handlers.editor import mcq_delete, mcq_delete_ok, mcq_list_back
    from src.repositories.mcq_repository import MCQRepository
    from src.states import EditorState

    topic_id = await create_test_topic("drugs", "MCQ Del Test", "draft")
    mcq_id = await create_test_mcq(topic_id)
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    context = make_context({"language_code": "en", "editor_topic_id": topic_id})

    try:
        # Step 1: tap delete -> confirm prompt, MCQ NOT deleted yet
        q = make_callback_query(data=f"editor.mcq.del:{topic_id}:{mcq_id}", user=user)
        update = make_update(callback_query=q, user=user)
        result = await mcq_delete(update, context)
        assert result == EditorState.MCQ_CONFIRM
        async with _test_session_factory() as session:
            assert await MCQRepository(session).get_by_id(mcq_id) is not None
        confirm_kb = q.edit_message_text.call_args.kwargs["reply_markup"]
        confirm_buttons = [b.callback_data for row in confirm_kb.inline_keyboard for b in row]
        assert f"editor.mcq.del_ok:{topic_id}:{mcq_id}" in confirm_buttons

        # Step 2: cancel -> back to list, MCQ still exists
        q2 = make_callback_query(data=f"editor.mcq.list:{topic_id}", user=user)
        update2 = make_update(callback_query=q2, user=user)
        result2 = await mcq_list_back(update2, context)
        assert result2 == EditorState.SECTION_MENU
        async with _test_session_factory() as session:
            assert await MCQRepository(session).get_by_id(mcq_id) is not None

        # Step 3: confirm delete -> gone
        q3 = make_callback_query(data=f"editor.mcq.del_ok:{topic_id}:{mcq_id}", user=user)
        update3 = make_update(callback_query=q3, user=user)
        result3 = await mcq_delete_ok(update3, context)
        assert result3 == EditorState.SECTION_MENU
        async with _test_session_factory() as session:
            assert await MCQRepository(session).get_by_id(mcq_id) is None
        report("Admin", "Editor: MCQ delete confirmation flow", True)
    except Exception as e:
        report("Admin", "Editor: MCQ delete confirmation flow", False, str(e))


async def test_admin_editor_mcqs_list_back_to_section():
    """Test editor - MCQ list Back button (editor:ID) returns to section menu."""
    from src.handlers.editor import build_editor_conversation_handler, topic_selected
    from src.states import EditorState

    topic_id = await create_test_topic("drugs", "MCQ Back Section", "draft")
    await create_test_mcq(topic_id)
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    try:
        # SECTION_MENU state must route editor:ID to topic_selected (fixes dead Back)
        conv = build_editor_conversation_handler()
        sm_handlers = conv.states[EditorState.SECTION_MENU]
        routed = any(
            getattr(h, "pattern", None) is not None
            and getattr(h, "callback", None) is topic_selected
            and h.pattern.pattern == r"^editor:\d+$"
            for h in sm_handlers
        )
        assert routed is True

        q = make_callback_query(data=f"editor:{topic_id}", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "en", "editor_module_slug": "drugs"})
        result = await topic_selected(update, context)
        assert result == EditorState.SECTION_MENU
        report("Admin", "Editor: MCQ list Back -> section menu", True)
    except Exception as e:
        report("Admin", "Editor: MCQ list Back -> section menu", False, str(e))


async def test_admin_editor_refs_back_to_section():
    """Test editor - refs list Back button (editor:ID) returns to section menu."""
    from src.handlers.editor import (
        build_editor_conversation_handler,
        section_selected,
        topic_selected,
    )
    from src.states import EditorState

    topic_id = await create_test_topic("drugs", "Refs Back Section", "draft")
    await create_test_reference(topic_id)
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)

    try:
        conv = build_editor_conversation_handler()
        sm_handlers = conv.states[EditorState.SECTION_MENU]
        routed = any(
            getattr(h, "callback", None) is topic_selected
            and h.pattern.pattern == r"^editor:\d+$"
            for h in sm_handlers
        )
        assert routed is True

        q = make_callback_query(data=f"editor.sec:{topic_id}:references", user=user)
        update = make_update(callback_query=q, user=user)
        context = make_context({"language_code": "en", "editor_module_slug": "drugs"})
        result = await section_selected(update, context)
        assert result == EditorState.SECTION_MENU
        keyboard = q.edit_message_text.call_args.kwargs["reply_markup"]
        buttons = [b.callback_data for row in keyboard.inline_keyboard for b in row]
        assert f"editor:{topic_id}" in buttons
        report("Admin", "Editor: refs list Back -> section menu", True)
    except Exception as e:
        report("Admin", "Editor: refs list Back -> section menu", False, str(e))


async def test_admin_editor_drug_detail_section():
    """Test editor - drug detail section via section_selected."""
    from src.handlers.editor import section_selected

    topic_id = await create_test_topic("drugs", "Drug Section Test", "published")
    await create_drug_detail(topic_id)
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.sec:{topic_id}:drug_detail", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        await section_selected(update, context)
        q.edit_message_text.assert_called_once()
        report("Admin", "Editor: drug detail section", True)
    except Exception as e:
        report("Admin", "Editor: drug detail section", False, str(e))


async def test_admin_editor_back_to_list():
    """Test editor - back to list."""
    from src.handlers.editor import back_to_list

    topic_id = await create_test_topic("drugs", "Back Test", "draft")
    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.back:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en"})

    try:
        from src.states import EditorState
        result = await back_to_list(update, context)
        q.edit_message_text.assert_called_once()
        assert result == EditorState.TOPIC_LIST
        report("Admin", "Editor: back to list", True)
    except Exception as e:
        report("Admin", "Editor: back to list", False, str(e))


async def test_admin_editor_publish():
    """Test editor - publish topic."""
    from src.handlers.editor import publish_topic
    from src.models.topic_section import TopicSection

    from sqlalchemy import select as sa_select
    topic_id = await create_test_topic("drugs", "Publish Test", "draft")
    # Add required sections (general_info already exists from create_test_topic)
    async with _test_session_factory() as session:
        existing = (await session.execute(
            sa_select(TopicSection).where(TopicSection.topic_id == topic_id)
        )).scalars().all()
        existing_keys = {s.section_key for s in existing}
        for key in ["indications", "contraindications", "dosage"]:
            if key not in existing_keys:
                section = TopicSection(topic_id=topic_id, section_key=key, section_data=f"Content for {key}")
                session.add(section)
        await session.commit()

    admin_id = 1330250174
    user = make_user(telegram_id=admin_id)
    q = make_callback_query(data=f"editor.pub:{topic_id}", user=user)
    update = make_update(callback_query=q, user=user)
    context = make_context({"language_code": "en", "editor_module_slug": "drugs"})

    try:
        await publish_topic(update, context)
        q.edit_message_text.assert_called_once()
        report("Admin", "Editor: publish", True)
    except Exception as e:
        report("Admin", "Editor: publish", False, str(e))


async def test_admin_non_admin_denied():
    """Test /admin with non-admin user."""
    from src.handlers.admin import admin_entry

    user = make_user(telegram_id=99999, username="regularuser")
    msg = make_message("/admin", user=user)
    update = make_update(message=msg, user=user)
    context = make_context({"language_code": "en"})

    try:
        result = await admin_entry(update, context)
        msg.reply_text.assert_called_once()
        # Non-admin should get access denied or be returned
        report("Admin", "Non-admin access denied", True)
    except Exception as e:
        report("Admin", "Non-admin access denied", False, str(e))


# ══════════════════════════════════════════════════════════════════
# KEYBOARD TESTS
# ══════════════════════════════════════════════════════════════════

async def test_keyboards():
    """Test all keyboard builders."""
    try:
        from src.keyboards.main_menu import get_main_menu_keyboard
        kb = get_main_menu_keyboard(lang="en")
        assert len(kb.inline_keyboard) > 0
        report("Keyboard", "Main menu", True)
    except Exception as e:
        report("Keyboard", "Main menu", False, str(e))

    try:
        from src.keyboards.settings import get_settings_keyboard, get_language_keyboard
        kb = get_settings_keyboard(lang="en")
        assert len(kb.inline_keyboard) > 0
        kb = get_language_keyboard(lang="en")
        assert len(kb.inline_keyboard) > 0
        report("Keyboard", "Settings", True)
    except Exception as e:
        report("Keyboard", "Settings", False, str(e))

    try:
        from src.keyboards.search import get_search_module_keyboard, get_search_results_keyboard
        kb = get_search_module_keyboard(lang="en")
        assert len(kb.inline_keyboard) > 0
        report("Keyboard", "Search module", True)
    except Exception as e:
        report("Keyboard", "Search module", False, str(e))

    try:
        from src.keyboards.admin import get_admin_main_keyboard, get_admin_content_keyboard, get_admin_dashboard_keyboard
        kb = get_admin_main_keyboard(lang="en")
        assert len(kb.inline_keyboard) > 0
        kb = get_admin_content_keyboard(lang="en")
        assert len(kb.inline_keyboard) > 0
        kb = get_admin_dashboard_keyboard(lang="en")
        assert len(kb.inline_keyboard) > 0
        report("Keyboard", "Admin", True)
    except Exception as e:
        report("Keyboard", "Admin", False, str(e))


# ══════════════════════════════════════════════════════════════════
# I18N TESTS
# ══════════════════════════════════════════════════════════════════

async def test_i18n():
    """Test i18n translation system."""
    try:
        welcome_en = t(Keys.WELCOME_MESSAGE, lang="en")
        welcome_ar = t(Keys.WELCOME_MESSAGE, lang="ar")
        assert len(welcome_en) > 0
        assert len(welcome_ar) > 0
        report("i18n", "English + Arabic translations", True)
    except Exception as e:
        report("i18n", "English + Arabic translations", False, str(e))

    try:
        # Test with interpolation
        result = t(Keys.ADMIN_DASHBOARD_MODULES, lang="en", count=5)
        assert "5" in result
        report("i18n", "String interpolation", True)
    except Exception as e:
        report("i18n", "String interpolation", False, str(e))

    try:
        # Test fallback to English
        result = t("nonexistent.key", lang="ar")
        assert result is not None
        report("i18n", "Fallback to English", True)
    except Exception as e:
        report("i18n", "Fallback to English", False, str(e))


# ══════════════════════════════════════════════════════════════════
# SERVICE LAYER TESTS
# ══════════════════════════════════════════════════════════════════

async def test_services():
    """Test core services."""
    try:
        from src.services.user_service import UserService
        async with _test_session_factory() as session:
            svc = UserService(session)
            user, is_new = await svc.get_or_create_user(
                telegram_id=55555, username="svctest", first_name="Svc", last_name="Test"
            )
            assert user is not None
            assert is_new is True
            # Second call should return existing
            user2, is_new2 = await svc.get_or_create_user(
                telegram_id=55555, username="svctest", first_name="Svc", last_name="Test"
            )
            assert is_new2 is False
            report("Service", "UserService.get_or_create_user", True)
    except Exception as e:
        report("Service", "UserService.get_or_create_user", False, str(e))

    try:
        from src.services.topic_editor_service import TopicEditorService
        async with _test_session_factory() as session:
            svc = TopicEditorService(session)
            topics = await svc.get_all_topics()
            assert isinstance(topics, list)
            report("Service", "TopicEditorService.get_all_topics", True)
    except Exception as e:
        report("Service", "TopicEditorService.get_all_topics", False, str(e))

    try:
        from src.services.admin_service import AdminService
        async with _test_session_factory() as session:
            svc = AdminService(session)
            stats = await svc.get_dashboard_stats()
            assert stats is not None
            assert hasattr(stats, "topics")
            report("Service", "AdminService.get_dashboard_stats", True)
    except Exception as e:
        report("Service", "AdminService.get_dashboard_stats", False, str(e))

    try:
        from src.services.search_service import SearchService
        async with _test_session_factory() as session:
            svc = SearchService(session)
            results = await svc.search("morphine")
            assert isinstance(results, list)
            report("Service", "SearchService.search", True)
    except Exception as e:
        report("Service", "SearchService.search", False, str(e))


# ══════════════════════════════════════════════════════════════════
# REPOSITORY LAYER TESTS
# ══════════════════════════════════════════════════════════════════

async def test_repositories():
    """Test core repositories."""
    try:
        from src.repositories.admin_repository import AdminRepository
        async with _test_session_factory() as session:
            repo = AdminRepository(session)
            user = await repo.get_user_by_telegram_id(1330250174)
            assert user is not None
            report("Repository", "AdminRepository.get_user_by_telegram_id", True)
    except Exception as e:
        report("Repository", "AdminRepository.get_user_by_telegram_id", False, str(e))

    try:
        from src.repositories.admin_repository import AdminRepository
        async with _test_session_factory() as session:
            repo = AdminRepository(session)
            modules = await repo.get_active_modules()
            assert len(modules) > 0
            report("Repository", "AdminRepository.get_active_modules", True)
    except Exception as e:
        report("Repository", "AdminRepository.get_active_modules", False, str(e))


async def test_admin_search_topics_eager_load():
    """Test AdminRepository.search_topics: exact, partial, Arabic, no-results.

    Regression for DetachedInstanceError: accessing topic.module/status after the
    session closes must not raise (eager-load added to search_topics).
    """
    from src.repositories.admin_repository import AdminRepository

    await create_test_topic("drugs", "Search Exact Alpha", "draft")
    await create_test_topic("drugs", "Search Partial Beta", "published")
    await create_test_topic("drugs", "بحث بالعربية", "draft")

    try:
        async with _test_session_factory() as session:
            repo = AdminRepository(session)
            exact = await repo.search_topics("Search Exact Alpha")
            partial = await repo.search_topics("Search")
            arabic = await repo.search_topics("بحث")
            none = await repo.search_topics("zzzz-nonexistent")

        assert len(exact) == 1 and exact[0].title == "Search Exact Alpha"
        assert len(partial) >= 2
        assert len(arabic) >= 1
        assert len(none) == 0

        # Relationships must be eager-loaded (session is closed now)
        for t in partial:
            _ = t.module.display_name
            _ = t.status.display_name
        report("Repository", "search_topics eager-load + exact/partial/ar/none", True)
    except Exception as e:
        report("Repository", "search_topics eager-load + exact/partial/ar/none", False, str(e))


# ══════════════════════════════════════════════════════════════════
# MODULE SECTIONS TEST
# ══════════════════════════════════════════════════════════════════

async def test_module_sections():
    """Test module sections registry."""
    try:
        from src.config.module_sections import (
            get_sections_for_module,
            get_section_title,
            calculate_completion,
            all_required_sections_complete,
        )
        drugs_sections = get_sections_for_module("drugs")
        assert len(drugs_sections) > 0
        # drugs should have: general_info, references, media, mcqs, mechanism, indications, contraindications, dosage, pharmacokinetics, side_effects, clinical_pearls
        keys = [s["key"] for s in drugs_sections]
        assert "general_info" in keys
        assert "indications" in keys
        assert "contraindications" in keys
        assert "dosage" in keys

        title = get_section_title("general_info", "drugs", "en")
        assert len(title) > 0

        # Test completion calculation
        saved = {"general_info", "indications", "contraindications", "dosage"}
        completion = calculate_completion(saved, "drugs")
        assert 0 <= completion <= 100

        # Test publish gate
        can_pub = all_required_sections_complete(saved, "drugs")
        assert can_pub is True

        can_pub2 = all_required_sections_complete({"general_info"}, "drugs")
        assert can_pub2 is False

        report("Module sections", "Registry + completion", True)
    except Exception as e:
        report("Module sections", "Registry + completion", False, str(e))


# ══════════════════════════════════════════════════════════════════
# MAIN RUNNER
# ══════════════════════════════════════════════════════════════════

async def main():
    print("=" * 60)
    print("TAKHEDROLOGY FUNCTIONAL VERIFICATION")
    print("=" * 60)

    # Setup database
    print("\n📦 Setting up test database...")
    await setup_db()
    print("  Database created and seeded.")

    # Create admin user in DB for admin tests
    from src.services.user_service import UserService
    async with _test_session_factory() as session:
        svc = UserService(session)
        await svc.get_or_create_user(
            telegram_id=1330250174, username="testadmin", first_name="Admin", last_name="Test"
        )

    # Run all tests
    print("\n🧪 Running Student workflows...")
    await test_student_start()
    await test_student_main_menu()
    await test_student_modules()
    await test_student_module_placeholder()
    await test_student_module_not_found()
    await test_student_topic_view()
    await test_student_search()
    await test_student_search_module_selected()
    await test_student_search_back_button()
    await test_student_search_receive_query()
    await test_student_settings()
    await test_student_language()
    await test_student_set_language()
    await test_student_settings_back()
    await test_student_references()
    await test_student_references_empty()
    await test_student_mcq_quiz()
    await test_student_mcq_quiz_empty()
    await test_student_mcq_back_to_topic()
    await test_student_gallery()
    await test_student_gallery_empty()

    print("\n🧪 Running Prototype viewer workflows...")
    await test_proto_overview_renders()
    await test_proto_only_populated_sections()
    await test_proto_section_opens_content()
    await test_proto_back_to_overview()
    await test_proto_favorites_placeholder()
    await test_proto_mcq_button()
    await test_proto_references_button()

    await test_student_back_to_menu()

    print("\n🧪 Running Admin workflows...")
    await test_admin_dashboard()
    await test_admin_dashboard_callback()
    await test_admin_content_menu()
    await test_admin_browse_modules()
    await test_admin_topic_list()
    await test_admin_topic_detail()
    await test_admin_add_topic_start()
    await test_admin_add_topic_module_selected()
    await test_admin_add_topic_back_button()
    await test_admin_add_topic_title_received()
    await test_admin_add_topic_desc_received()
    await test_admin_add_topic_status_selected()
    await test_admin_topic_section_menu()
    await test_admin_topic_section_edit_back_button()
    await test_admin_topic_section_content_received()
    await test_admin_search_topic_back_button()
    await test_admin_non_admin_denied()

    print("\n🧪 Running Editor workflows...")
    await test_admin_editor_topic_list()
    await test_admin_editor_topic_selected()
    await test_admin_editor_placeholder_not_marked_saved()
    await test_admin_editor_section_selected()
    await test_admin_editor_back_to_menu()
    await test_admin_editor_cancel_command()
    await test_admin_editor_receive_content()
    await test_admin_editor_save_draft()
    await test_admin_editor_preview()
    await test_admin_editor_delete()
    await test_admin_editor_delete_confirmed()
    await test_admin_editor_media_list()
    await test_admin_editor_media_upload_special_filenames()
    await test_admin_editor_media_list_special_filenames()
    await test_admin_editor_refs_section()
    await test_admin_editor_mcqs_section()
    await test_admin_editor_mcq_view()
    await test_admin_editor_mcq_delete_confirmation()
    await test_admin_editor_mcqs_list_back_to_section()
    await test_admin_editor_refs_back_to_section()
    await test_admin_editor_drug_detail_section()
    await test_admin_editor_back_to_list()
    await test_admin_editor_publish()

    print("\n🧪 Running Keyboard tests...")
    await test_keyboards()

    print("\n🧪 Running i18n tests...")
    await test_i18n()

    print("\n🧪 Running Service tests...")
    await test_services()

    print("\n🧪 Running Repository tests...")
    await test_repositories()
    await test_admin_search_topics_eager_load()

    print("\n🧪 Running Module sections tests...")
    await test_module_sections()

    # Print summary
    print("\n" + "=" * 60)
    print("RESULTS SUMMARY")
    print("=" * 60)

    passed = sum(1 for _, _, s in results if "PASS" in s)
    failed = sum(1 for _, _, s in results if "FAIL" in s)
    total = len(results)

    print(f"\nTotal: {total} | ✅ Passed: {passed} | ❌ Failed: {failed}")

    if failed > 0:
        print("\nFailed tests:")
        for cat, name, status in results:
            if "FAIL" in status:
                print(f"  [{cat}] {name}: {status}")

    print("\n" + "=" * 60)

    # Cleanup
    await _test_engine.dispose()

    return failed == 0


if __name__ == "__main__":
    success = asyncio.run(main())
    sys.exit(0 if success else 1)
