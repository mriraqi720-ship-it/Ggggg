"""Regression tests for deleting imported topics.

Imported topics (e.g. via the Excel drug importer) create dependent rows in
sidecar tables (DrugDetail, Reference, topic_media junction, TopicSections,
MCQs, revisions). Before the fix, deleting such a topic failed with::

    sqlite3.IntegrityError: NOT NULL constraint failed: drug_details.topic_id

because SQLite does not enforce foreign keys in this project (PRAGMA
foreign_keys is off), so DB-level ON DELETE CASCADE never fires, and the
ORM relationships have no passive_deletes/cascade configured, so
``session.delete(topic)`` tried to NULL the NOT NULL child FKs.

The fix explicitly deletes every dependent row before the topic row. These
tests assert that a topic with all dependent record types is deleted
successfully and that no orphaned rows remain.
"""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

import pytest

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

# File-backed test DB (in-memory SQLite breaks across pytest-asyncio loops)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool
from sqlalchemy import select

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_delete_test_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

import src.core.database.engine as _engine_mod

from src.core.database.base import Base
import src.models  # noqa: F401  (registers all tables)
from src.core.database.seed import seed_all


@pytest.fixture(scope="module", autouse=True)
def _setup_db():
    async def _setup():
        async with _test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        async with _test_session_factory() as session:
            await seed_all(session)
            from src.services.user_service import UserService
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


async def _create_imported_topic(session) -> int:
    """Create a topic exactly as the Excel importer does:
    Topic + DrugDetail + TopicSections + Reference + topic_media + MCQ.
    """
    from sqlalchemy import delete

    from src.models.content_status import ContentStatus
    from src.models.drug_detail import DrugDetail
    from src.models.mcq_question import MCQQuestion
    from src.models.media import Media
    from src.models.media_type import MediaType
    from src.models.module import Module
    from src.models.reference import Reference
    from src.models.topic import Topic
    from src.models.topic_mcq import topic_mcqs
    from src.models.topic_media import topic_media
    from src.models.topic_section import TopicSection
    from src.models.user import User

    # Clean slate for this test
    await session.execute(delete(TopicSection))
    await session.execute(delete(topic_media))
    await session.execute(delete(topic_mcqs))
    await session.execute(delete(DrugDetail))
    await session.execute(delete(Reference))
    await session.execute(delete(MCQQuestion))
    await session.execute(delete(Media))
    await session.execute(delete(Topic))
    await session.flush()

    mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one()
    status = (await session.execute(select(ContentStatus).where(ContentStatus.name == "draft"))).scalar_one()
    user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one()
    mtype = (await session.execute(select(MediaType))).scalars().first()

    topic = Topic(
        module_id=mod.id,
        slug="test-imported-drug",
        title="Imported Test Drug",
        description="Imported description",
        status_id=status.id,
        created_by=user.id,
    )
    session.add(topic)
    await session.flush()

    session.add(
        DrugDetail(
            topic_id=topic.id,
            generic_name="Imported Test Drug",
            trade_names='["Test Trade"]',
            drug_class="Test class",
        )
    )

    session.add(
        TopicSection(
            topic_id=topic.id,
            section_key="general_info",
            section_data='{"text": "Some info", "entities": []}',
        )
    )

    session.add(
        Reference(
            topic_id=topic.id,
            title="Imported reference",
            reference_type_id=2,
        )
    )

    media = Media(
        media_type="image",
        storage_path="/tmp/testfile123.jpg",
        file_name="testfile123.jpg",
        title="Test image",
        uploaded_by=user.id,
    )
    session.add(media)
    await session.flush()
    await session.execute(topic_media.insert().values(topic_id=topic.id, media_id=media.id))

    mcq = MCQQuestion(
        module_id=mod.id,
        question="Test question?",
        option_a="A",
        option_b="B",
        option_c="C",
        option_d="D",
        correct_answer="A",
        created_by=user.id,
    )
    session.add(mcq)
    await session.flush()
    await session.execute(topic_mcqs.insert().values(topic_id=topic.id, question_id=mcq.id))

    await session.commit()
    return topic.id


async def test_delete_imported_topic():
    """The exact imported-topic scenario must delete without error."""
    from src.services.topic_editor_service import TopicEditorService

    async with _test_session_factory() as session:
        topic_id = await _create_imported_topic(session)

    async with _test_session_factory() as session:
        service = TopicEditorService(session)
        deleted = await service.delete_topic(topic_id)
        assert deleted is True

    from src.models.drug_detail import DrugDetail
    from src.models.reference import Reference
    from src.models.topic import Topic
    from src.models.topic_mcq import topic_mcqs
    from src.models.topic_media import topic_media
    from src.models.topic_section import TopicSection

    async with _test_session_factory() as session:
        assert (await session.execute(select(Topic).where(Topic.id == topic_id))).scalar_one_or_none() is None
        assert (await session.execute(select(DrugDetail).where(DrugDetail.topic_id == topic_id))).scalar_one_or_none() is None
        assert (await session.execute(select(Reference).where(Reference.topic_id == topic_id))).scalar_one_or_none() is None
        assert (await session.execute(select(TopicSection).where(TopicSection.topic_id == topic_id))).scalar_one_or_none() is None
        assert (await session.execute(select(topic_media).where(topic_media.c.topic_id == topic_id))).scalar_one_or_none() is None
        assert (await session.execute(select(topic_mcqs).where(topic_mcqs.c.topic_id == topic_id))).scalar_one_or_none() is None


async def test_delete_manually_created_topic():
    """A plain manually-created topic (no dependents) still deletes."""
    from src.models.content_status import ContentStatus
    from src.models.module import Module
    from src.models.topic import Topic
    from src.models.user import User

    from src.services.topic_editor_service import TopicEditorService

    async with _test_session_factory() as session:
        mod = (await session.execute(select(Module).where(Module.slug == "airway"))).scalar_one()
        status = (await session.execute(select(ContentStatus).where(ContentStatus.name == "draft"))).scalar_one()
        user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one()
        topic = Topic(
            module_id=mod.id,
            slug="test-manual-topic",
            title="Manual Topic",
            status_id=status.id,
            created_by=user.id,
        )
        session.add(topic)
        await session.commit()
        topic_id = topic.id

    async with _test_session_factory() as session:
        service = TopicEditorService(session)
        deleted = await service.delete_topic(topic_id)
        assert deleted is True

    async with _test_session_factory() as session:
        assert (await session.execute(select(Topic).where(Topic.id == topic_id))).scalar_one_or_none() is None
