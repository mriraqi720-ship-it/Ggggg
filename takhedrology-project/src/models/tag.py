"""Tag model for Takhedrology bot.

This model provides reusable content categorization across the platform.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic


class Tag(BaseModel):
    """Tag model for content categorization.

    Reusable across all modules for flexible content tagging.
    Supports many-to-many relationships with topics.

    Attributes:
        id: Primary key (inherited from BaseModel)
        name: Tag name (unique)
        slug: URL-friendly identifier (unique)
        description: Tag explanation
        color: UI color code (optional)
        is_active: Enable/disable flag
        created_at: Record creation timestamp (inherited from BaseModel)
        updated_at: Last modification timestamp (inherited from BaseModel)
    """

    __tablename__ = "tags"

    name: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        comment="Tag name",
    )

    slug: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        comment="URL-friendly identifier",
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Tag explanation",
    )

    color: Mapped[str | None] = mapped_column(
        String(7),
        nullable=True,
        default=None,
        comment="UI color code (#FF5733)",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Enable/disable flag",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    topics: Mapped[list[Topic]] = relationship(
        "Topic",
        secondary="topic_tags",
        backref="tags",
        lazy="select",
        doc="Topics with this tag",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        # Indexes
        Index("idx_tags_name", "name", unique=True),
        Index("idx_tags_slug", "slug", unique=True),
        Index("idx_tags_active", "is_active"),
        # Table comment
        {"comment": "Content categorization tags"},
    )

    # =========================================================================
    # Methods
    # =========================================================================

    def __repr__(self) -> str:
        return f"<Tag(id={self.id}, name='{self.name}')>"
