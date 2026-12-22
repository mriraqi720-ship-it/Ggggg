"""Service for Reference operations.

Business logic for scientific citations.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.reference import Reference
from src.repositories.reference_repository import ReferenceRepository


class ReferenceService:
    """Service for Reference operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ReferenceRepository(session)

    async def add_reference(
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
        """Add a reference to a topic."""
        ref = await self.repo.create(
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
        await self.session.commit()
        return ref

    async def get_references(self, topic_id: int) -> list[Reference]:
        """Get all references for a topic."""
        return await self.repo.get_for_topic(topic_id)

    async def get_reference(self, reference_id: int) -> Reference | None:
        """Get a single reference by ID."""
        return await self.repo.get_by_id(reference_id)

    async def remove_reference(self, reference_id: int) -> bool:
        """Delete a reference."""
        result = await self.repo.delete(reference_id)
        if result:
            await self.session.commit()
        return result

    async def get_reference_types(self):
        """Get all active reference types."""
        return await self.repo.get_reference_types()

    def format_reference(self, ref: Reference, index: int) -> str:
        """Format a reference as a numbered citation.

        Output format:
        [1] Authors. Title. Journal; Year; Vol:Pages. DOI
        """
        parts: list[str] = []
        parts.append(f"[{index}]")

        if ref.authors:
            parts.append(f"{ref.authors}.")

        parts.append(f"{ref.title}.")

        if ref.journal:
            journal_part = ref.journal
            if ref.year:
                journal_part += f"; {ref.year}"
            if ref.volume:
                journal_part += f"; {ref.volume}"
            if ref.pages:
                journal_part += f":{ref.pages}"
            parts.append(journal_part + ".")
        elif ref.year:
            parts.append(f"{ref.year}.")

        if ref.doi:
            parts.append(f"DOI: {ref.doi}")

        if ref.url:
            parts.append(ref.url)

        return " ".join(parts)
