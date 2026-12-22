"""Repository for Reference database operations.

Handles CRUD for scientific citations linked to topics.
"""

from __future__ import annotations

from sqlalchemy import select, update, func
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.reference import Reference
from src.models.reference_type import ReferenceType


class ReferenceRepository:
    """Repository for Reference CRUD operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def create(
        self,
        topic_id: int,
        reference_type_id: int,
        title: str,
        authors: str | None = None,
        journal: str | None = None,
        year: int | None = None,
        volume: str | None = None,
        pages: str | None = None,
        pmid: str | None = None,
        doi: str | None = None,
        url: str | None = None,
    ) -> Reference:
        """Create a new reference."""
        ref = Reference(
            topic_id=topic_id,
            reference_type_id=reference_type_id,
            title=title,
            authors=authors,
            journal=journal,
            year=year,
            volume=volume,
            pages=pages,
            pmid=pmid,
            doi=doi,
            url=url,
        )
        self.session.add(ref)
        await self.session.flush()
        return ref

    async def get_by_id(self, reference_id: int) -> Reference | None:
        """Get a reference by ID with reference_type loaded."""
        result = await self.session.execute(
            select(Reference)
            .where(Reference.id == reference_id)
            .options(selectinload(Reference.reference_type))
        )
        return result.scalar_one_or_none()

    async def get_for_topic(self, topic_id: int) -> list[Reference]:
        """Get all references for a topic, ordered by ID (insertion order)."""
        result = await self.session.execute(
            select(Reference)
            .where(Reference.topic_id == topic_id)
            .options(selectinload(Reference.reference_type))
            .order_by(Reference.id)
        )
        return list(result.scalars().all())

    async def count_for_topic(self, topic_id: int) -> int:
        """Count references for a topic."""
        result = await self.session.execute(
            select(func.count()).select_from(Reference).where(Reference.topic_id == topic_id)
        )
        return result.scalar_one() or 0

    async def update(self, reference_id: int, **kwargs) -> bool:
        """Update reference fields. Returns True if updated."""
        result = await self.session.execute(
            update(Reference).where(Reference.id == reference_id).values(**kwargs)
        )
        return result.rowcount > 0

    async def delete(self, reference_id: int) -> bool:
        """Delete a reference. Returns True if deleted."""
        ref = await self.get_by_id(reference_id)
        if not ref:
            return False
        await self.session.delete(ref)
        return True

    async def get_reference_types(self) -> list[ReferenceType]:
        """Get all active reference types, ordered by display_order."""
        result = await self.session.execute(
            select(ReferenceType)
            .where(ReferenceType.is_active.is_(True))
            .order_by(ReferenceType.display_order, ReferenceType.id)
        )
        return list(result.scalars().all())

    async def get_reference_type_by_id(self, rt_id: int) -> ReferenceType | None:
        """Get a reference type by ID."""
        result = await self.session.execute(
            select(ReferenceType).where(ReferenceType.id == rt_id)
        )
        return result.scalar_one_or_none()
