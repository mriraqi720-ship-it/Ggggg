"""Repository for TopicSection database operations."""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.content_status import ContentStatus
from src.models.topic import Topic
from src.models.topic_section import TopicSection


class TopicSectionRepository:
    """Repository for TopicSection database operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_topic(self, topic_id: int) -> Topic | None:
        stmt = (
            select(Topic)
            .where(Topic.id == topic_id)
            .options(selectinload(Topic.module))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_topic_with_status(self, topic_id: int) -> Topic | None:
        """Get topic with both module and status eagerly loaded.

        Use this when you need to access topic.status.display_name
        without triggering MissingGreenlet from lazy loading.
        """
        stmt = (
            select(Topic)
            .where(Topic.id == topic_id)
            .options(
                selectinload(Topic.module),
                selectinload(Topic.status),
            )
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_sections(self, topic_id: int) -> list[TopicSection]:
        stmt = (
            select(TopicSection)
            .where(TopicSection.topic_id == topic_id)
            .order_by(TopicSection.id)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_section(self, topic_id: int, section_key: str) -> TopicSection | None:
        stmt = select(TopicSection).where(
            TopicSection.topic_id == topic_id,
            TopicSection.section_key == section_key,
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def upsert_section(
        self, topic_id: int, section_key: str, section_data: str
    ) -> TopicSection:
        existing = await self.get_section(topic_id, section_key)
        if existing:
            existing.section_data = section_data
            await self.session.flush()
            return existing

        section = TopicSection(
            topic_id=topic_id,
            section_key=section_key,
            section_data=section_data,
        )
        self.session.add(section)
        await self.session.flush()
        return section

    async def delete_topic(self, topic_id: int) -> None:
        """Delete a topic and all its dependent records.

        SQLite in this project never enables foreign key enforcement
        (PRAGMA foreign_keys stays off), so the DB-level ON DELETE CASCADE
        constraints never fire. The ORM relationships on Topic have no
        passive_deletes/cascade configured either, so ``session.delete(topic)``
        would try to NULL the NOT NULL child FKs (e.g. drug_details.topic_id)
        and raise IntegrityError. Every dependent row is therefore deleted
        explicitly first, then the topic row itself.
        """
        from sqlalchemy import delete, or_

        from src.models.airway_detail import AirwayDetail
        from src.models.calculator_detail import CalculatorDetail
        from src.models.clinical_note import ClinicalNote
        from src.models.drug_detail import DrugDetail
        from src.models.lecture_detail import LectureDetail
        from src.models.protocol_detail import ProtocolDetail
        from src.models.reference import Reference
        from src.models.topic_mcq import topic_mcqs
        from src.models.topic_media import topic_media
        from src.models.topic_prerequisite import topic_prerequisites
        from src.models.topic_relation import topic_relations
        from src.models.topic_revision import TopicRevision
        from src.models.topic_revision_media import topic_revision_media
        from src.models.topic_tag import topic_tags
        from src.models.user_quiz_progress import UserQuizProgress
        from src.models.ventilator_detail import VentilatorDetail

        # Revisions and their media junction (revision_media links to
        # topic_revisions, which is per-topic).
        revision_ids = select(TopicRevision.id).where(TopicRevision.topic_id == topic_id)
        await self.session.execute(
            delete(topic_revision_media).where(
                topic_revision_media.c.topic_revision_id.in_(revision_ids)
            )
        )
        await self.session.execute(
            delete(TopicRevision).where(TopicRevision.topic_id == topic_id)
        )

        # Junction tables (many-to-many links)
        await self.session.execute(
            delete(topic_media).where(topic_media.c.topic_id == topic_id)
        )
        await self.session.execute(
            delete(topic_mcqs).where(topic_mcqs.c.topic_id == topic_id)
        )
        await self.session.execute(
            delete(topic_tags).where(topic_tags.c.topic_id == topic_id)
        )

        # Self-referencing junctions: the topic may appear on either side.
        await self.session.execute(
            delete(topic_prerequisites).where(
                or_(
                    topic_prerequisites.c.topic_id == topic_id,
                    topic_prerequisites.c.prerequisite_id == topic_id,
                )
            )
        )
        await self.session.execute(
            delete(topic_relations).where(
                or_(
                    topic_relations.c.topic_id == topic_id,
                    topic_relations.c.related_topic_id == topic_id,
                )
            )
        )

        # Sidecar tables with NOT NULL topic_id FKs
        await self.session.execute(
            delete(DrugDetail).where(DrugDetail.topic_id == topic_id)
        )
        await self.session.execute(
            delete(Reference).where(Reference.topic_id == topic_id)
        )
        await self.session.execute(
            delete(ClinicalNote).where(ClinicalNote.topic_id == topic_id)
        )
        await self.session.execute(
            delete(AirwayDetail).where(AirwayDetail.topic_id == topic_id)
        )
        await self.session.execute(
            delete(VentilatorDetail).where(VentilatorDetail.topic_id == topic_id)
        )
        await self.session.execute(
            delete(LectureDetail).where(LectureDetail.topic_id == topic_id)
        )
        await self.session.execute(
            delete(ProtocolDetail).where(ProtocolDetail.topic_id == topic_id)
        )
        await self.session.execute(
            delete(CalculatorDetail).where(CalculatorDetail.topic_id == topic_id)
        )
        await self.session.execute(
            delete(UserQuizProgress).where(UserQuizProgress.topic_id == topic_id)
        )

        # Sections and the topic row itself. The topic row is removed with a
        # plain Core DELETE (not session.delete) so the ORM does not try to
        # manage any loaded relationships/junction rows during the delete.
        await self.session.execute(
            delete(TopicSection).where(TopicSection.topic_id == topic_id)
        )
        await self.session.execute(delete(Topic).where(Topic.id == topic_id))
        await self.session.flush()

    async def get_all_topics(self) -> list[Topic]:
        stmt = (
            select(Topic)
            .order_by(Topic.title)
            .options(selectinload(Topic.module))
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_content_status_by_name(self, name: str) -> ContentStatus | None:
        """Look up a ContentStatus by its internal name."""
        stmt = select(ContentStatus).where(ContentStatus.name == name)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
