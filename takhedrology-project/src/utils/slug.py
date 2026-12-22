"""Slug generation service.

Dedicated service responsible for creating URL-friendly slugs.
Future features (transliteration, custom slugs, reserved words)
should be added here.
"""

from __future__ import annotations

import re
import unicodedata

from sqlalchemy.ext.asyncio import AsyncSession


class SlugService:
    """Generate URL-friendly slugs with uniqueness guarantees.

    Usage:
        slug_service = SlugService(session)
        slug = await slug_service.generate_from_title("Propofol")
        # → "propofol"

        slug = await slug_service.generate_from_title("Propofol")
        # → "propofol-1" if "propofol" already exists
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def generate_from_title(self, title: str) -> str:
        """Generate a unique slug from a topic title.

        Converts the title to a URL-friendly format and ensures
        uniqueness by appending a numeric suffix if needed.

        Args:
            title: The topic title to slugify.

        Returns:
            A unique, URL-friendly slug string.

        Raises:
            ValueError: If a unique slug cannot be generated.
        """
        base = self._slugify(title)
        slug = base
        counter = 1

        while await self._slug_exists(slug):
            slug = f"{base[:90]}-{counter}"
            counter += 1
            if counter > 999:
                raise ValueError(
                    f"Could not generate unique slug for '{title}'"
                )

        return slug

    async def _slug_exists(self, slug: str) -> bool:
        """Check if a slug already exists in the topics table."""
        from src.models.topic import Topic
        from sqlalchemy import select, func

        stmt = select(func.count()).select_from(Topic).where(
            Topic.slug == slug
        )
        result = await self.session.execute(stmt)
        count = result.scalar_one() or 0
        return count > 0

    @staticmethod
    def _slugify(value: str) -> str:
        """Convert a string to a URL-friendly slug.

        - Transliterates Unicode to ASCII
        - Lowercases
        - Replaces non-alphanumeric characters with hyphens
        - Strips leading/trailing hyphens
        - Truncates to 95 chars (leaving room for suffix)
        """
        value = unicodedata.normalize("NFKD", value)
        value = value.encode("ascii", "ignore").decode("ascii")
        value = value.lower()
        value = re.sub(r"[^a-z0-9]+", "-", value)
        value = value.strip("-")
        value = value[:95]

        if not value:
            value = "topic"

        return value
