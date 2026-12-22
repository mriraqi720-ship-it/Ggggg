"""Database seed data for reference tables.

Populates all reference/lookup tables with initial data.
Idempotent: checks for existing data before inserting.
"""

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.content_status import ContentStatus
from src.models.difficulty_level import DifficultyLevel
from src.models.image_type import ImageType
from src.models.media_type import MediaType
from src.models.module import Module
from src.models.platform import Platform
from src.models.reference_type import ReferenceType
from src.models.relation_type import RelationType
from src.models.tag import Tag
from src.models.user_role import UserRole

logger = logging.getLogger(__name__)


async def _count(session: AsyncSession, model: type) -> int:
    result = await session.execute(select(model))
    return len(result.scalars().all())


async def seed_user_roles(session: AsyncSession) -> None:
    if await _count(session, UserRole) > 0:
        return
    roles = [
        UserRole(name="student", display_name="Student", description="Standard learner account", display_order=1),
        UserRole(name="admin", display_name="Admin", description="Content management permissions", display_order=2),
    ]
    session.add_all(roles)
    await session.flush()
    logger.info("Seeded user_roles")


async def seed_modules(session: AsyncSession) -> None:
    if await _count(session, Module) > 0:
        return

    roots = [
        Module(slug="anesthesia", name="anesthesia", display_name="Anesthesia", description="Anesthesia knowledge base", icon="💉", display_order=1),
        Module(slug="intensive-care", name="intensive_care", display_name="Intensive Care", description="ICU and critical care", icon="🏥", display_order=2),
        Module(slug="lectures", name="lectures", display_name="Lectures", description="Structured lecture content", icon="📖", display_order=3),
        Module(slug="exams", name="exams", display_name="Exams", description="Assessment and practice", icon="📝", display_order=4),
        Module(slug="calculators", name="calculators", display_name="Medical Calculators", description="Clinical calculators for anesthesia", icon="🧮", display_order=6),
    ]
    session.add_all(roots)
    await session.flush()

    # Map root slugs to their IDs
    root_map = {r.slug: r.id for r in roots}

    children = [
        Module(slug="drugs", name="drugs", display_name="Drugs & Pharmacology", description="Drug database and pharmacology", icon="💊", parent_module_id=root_map["anesthesia"], display_order=1),
        Module(slug="airway", name="airway", display_name="Airway Management", description="Airway techniques and equipment", icon="🫁", parent_module_id=root_map["anesthesia"], display_order=2),
        Module(slug="ventilator", name="ventilator", display_name="Ventilators", description="Mechanical ventilation", icon="🌬️", parent_module_id=root_map["anesthesia"], display_order=3),
        Module(slug="protocols", name="protocols", display_name="Protocols", description="Clinical protocols and guidelines", icon="📋", parent_module_id=root_map["anesthesia"], display_order=4),
        Module(slug="monitoring", name="monitoring", display_name="Monitoring", description="Patient monitoring techniques", icon="📊", parent_module_id=root_map["anesthesia"], display_order=5),
        Module(slug="first-year", name="first_year", display_name="First Year", description="First year lectures", icon="1️⃣", parent_module_id=root_map["lectures"], display_order=1),
        Module(slug="second-year", name="second_year", display_name="Second Year", description="Second year lectures", icon="2️⃣", parent_module_id=root_map["lectures"], display_order=2),
        Module(slug="third-year", name="third_year", display_name="Third Year", description="Third year lectures", icon="3️⃣", parent_module_id=root_map["lectures"], display_order=3),
        Module(slug="mcq-bank", name="mcq_bank", display_name="MCQ Bank", description="Multiple choice questions", icon="❓", parent_module_id=root_map["exams"], display_order=1),
        Module(slug="clinical-cases", name="clinical_cases", display_name="Clinical Cases", description="Clinical case studies", icon="🔍", parent_module_id=root_map["exams"], display_order=2),
    ]
    session.add_all(children)
    await session.flush()
    logger.info("Seeded modules")


async def seed_difficulty_levels(session: AsyncSession) -> None:
    if await _count(session, DifficultyLevel) > 0:
        return
    levels = [
        DifficultyLevel(name="beginner", display_name="Beginner", description="Basic concepts for new learners", icon="🌱", color="#4CAF50", display_order=1),
        DifficultyLevel(name="intermediate", display_name="Intermediate", description="Building on fundamentals", icon="📚", color="#2196F3", display_order=2),
        DifficultyLevel(name="advanced", display_name="Advanced", description="Expert-level material", icon="🎯", color="#F44336", display_order=3),
    ]
    session.add_all(levels)
    await session.flush()
    logger.info("Seeded difficulty_levels")


async def seed_content_statuses(session: AsyncSession) -> None:
    if await _count(session, ContentStatus) > 0:
        return
    statuses = [
        ContentStatus(
            name="draft", display_name="Draft", description="Work in progress",
            is_visible_to_authors=True, is_visible_to_reviewers=False, is_visible_to_public=False,
            is_editable=True, requires_review=True, display_order=1,
        ),
        ContentStatus(
            name="in_review", display_name="Under Review", description="Awaiting review",
            is_visible_to_authors=True, is_visible_to_reviewers=True, is_visible_to_public=False,
            is_editable=False, requires_review=False, display_order=2,
        ),
        ContentStatus(
            name="published", display_name="Published", description="Live content",
            is_visible_to_authors=True, is_visible_to_reviewers=True, is_visible_to_public=True,
            is_editable=False, requires_review=False, display_order=3,
        ),
        ContentStatus(
            name="archived", display_name="Archived", description="No longer active",
            is_visible_to_authors=False, is_visible_to_reviewers=False, is_visible_to_public=False,
            is_editable=False, requires_review=False, display_order=4,
        ),
    ]
    session.add_all(statuses)
    await session.flush()
    logger.info("Seeded content_statuses")


async def seed_relation_types(session: AsyncSession) -> None:
    if await _count(session, RelationType) > 0:
        return
    types = [
        RelationType(name="related", display_name="Related", icon="🔗", is_bidirectional=True, display_order=1),
        RelationType(name="similar", display_name="Similar", icon="≈", is_bidirectional=True, display_order=2),
        RelationType(name="prerequisite", display_name="Prerequisite", icon="➡️", is_bidirectional=False, display_order=3),
        RelationType(name="contrasts", display_name="Contrasts", icon="⚖️", is_bidirectional=True, display_order=4),
    ]
    session.add_all(types)
    await session.flush()
    logger.info("Seeded relation_types")


async def seed_reference_types(session: AsyncSession) -> None:
    if await _count(session, ReferenceType) > 0:
        return
    types = [
        ReferenceType(name="journal_article", display_name="Journal Article", citation_format="{authors}. {title}. {journal}. {year};{volume}:{pages}.", display_order=1),
        ReferenceType(name="textbook", display_name="Textbook", citation_format="{authors}. {title}. {edition} ed. {publisher}; {year}.", display_order=2),
        ReferenceType(name="clinical_guideline", display_name="Clinical Guideline", citation_format="{organization}. {title}. {year}.", display_order=3),
        ReferenceType(name="website", display_name="Website", citation_format="{title}. Available at: {url}. Accessed: {date}.", display_order=4),
    ]
    session.add_all(types)
    await session.flush()
    logger.info("Seeded reference_types")


async def seed_media_types(session: AsyncSession) -> None:
    if await _count(session, MediaType) > 0:
        return
    types = [
        MediaType(name="image", display_name="Image", icon="🖼️", extensions=".jpg,.png,.gif,.webp", max_size_mb=10, display_order=1),
        MediaType(name="video", display_name="Video", icon="🎬", extensions=".mp4,.webm,.mov", max_size_mb=100, display_order=2),
        MediaType(name="pdf", display_name="PDF", icon="📄", extensions=".pdf", max_size_mb=50, display_order=3),
        MediaType(name="audio", display_name="Audio", icon="🎵", extensions=".mp3,.wav,.ogg", max_size_mb=20, display_order=4),
        MediaType(name="animation", display_name="Animation", icon="✨", extensions=".gif,.json", max_size_mb=10, display_order=5),
    ]
    session.add_all(types)
    await session.flush()
    logger.info("Seeded media_types")


async def seed_image_types(session: AsyncSession) -> None:
    if await _count(session, ImageType) > 0:
        return
    types = [
        ImageType(name="drug_photo", display_name="Drug Photo", display_order=1),
        ImageType(name="chemical_structure", display_name="Chemical Structure", display_order=2),
        ImageType(name="mechanism_diagram", display_name="Mechanism Diagram", display_order=3),
        ImageType(name="flowchart", display_name="Flowchart", display_order=4),
        ImageType(name="anatomy", display_name="Anatomy", display_order=5),
        ImageType(name="other", display_name="Other", display_order=6),
    ]
    session.add_all(types)
    await session.flush()
    logger.info("Seeded image_types")


async def seed_platforms(session: AsyncSession) -> None:
    if await _count(session, Platform) > 0:
        return
    platforms = [
        Platform(name="youtube", display_name="YouTube", base_url="https://youtube.com/watch?v={id}", icon="▶️"),
        Platform(name="telegram", display_name="Telegram", icon="✈️"),
        Platform(name="self_hosted", display_name="Self-Hosted", icon="🖥️"),
    ]
    session.add_all(platforms)
    await session.flush()
    logger.info("Seeded platforms")


async def seed_tags(session: AsyncSession) -> None:
    if await _count(session, Tag) > 0:
        return
    tags = [
        Tag(name="Pharmacology", slug="pharmacology", color="#FF9800"),
        Tag(name="Airway Management", slug="airway-management", color="#2196F3"),
        Tag(name="Ventilation", slug="ventilation", color="#4CAF50"),
        Tag(name="Critical Care", slug="critical-care", color="#F44336"),
        Tag(name="Pain Management", slug="pain-management", color="#9C27B0"),
        Tag(name="Regional Anesthesia", slug="regional-anesthesia", color="#00BCD4"),
        Tag(name="General Anesthesia", slug="general-anesthesia", color="#795548"),
        Tag(name="Monitoring", slug="monitoring", color="#607D8B"),
        Tag(name="Emergency", slug="emergency", color="#E91E63"),
    ]
    session.add_all(tags)
    await session.flush()
    logger.info("Seeded tags")


async def seed_all(session: AsyncSession) -> None:
    """Seed all reference tables. Idempotent."""
    await seed_user_roles(session)
    await seed_modules(session)
    await seed_difficulty_levels(session)
    await seed_content_statuses(session)
    await seed_relation_types(session)
    await seed_reference_types(session)
    await seed_media_types(session)
    await seed_image_types(session)
    await seed_platforms(session)
    await seed_tags(session)
    await session.commit()
    logger.info("All reference data seeded successfully")
