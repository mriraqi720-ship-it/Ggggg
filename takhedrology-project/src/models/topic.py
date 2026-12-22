"""Topic model for Takhedrology bot.

This model is the central entity for educational content.
It supports all modules through polymorphic association.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.content_status import ContentStatus
    from src.models.difficulty_level import DifficultyLevel
    from src.models.module import Module
    from src.models.reference import Reference
    from src.models.topic_revision import TopicRevision


class Topic(BaseModel):
    """Topic model for educational content.

    Central entity that stores content for all educational modules.
    Supports versioning, publishing workflow, and relationships.

    Attributes:
        id: Primary key (inherited from BaseModel)
        module_id: Foreign key to modules table
        slug: URL-friendly identifier (unique)
        title: Display title
        description: Short summary
        content: Rich text/Markdown content
        clinical_pearls: Expert tips
        difficulty_id: Foreign key to difficulty_levels
        estimated_time: Minutes to complete
        status_id: Foreign key to content_statuses
        is_featured: Homepage highlight flag
        view_count: Analytics counter
        like_count: Engagement counter
        current_revision_id: FK to topic_revisions (latest version)
        submitted_for_review_at: Review submission timestamp
        reviewed_by: Foreign key to users (reviewer)
        reviewed_at: Review timestamp
        review_notes: Review feedback
        published_at: Publication timestamp
        archived_at: Archive timestamp
        created_by: Foreign key to users (author)
        created_at: Record creation timestamp (inherited from BaseModel)
        updated_at: Last modification timestamp (inherited from BaseModel)
    """

    __tablename__ = "topics"

    # =========================================================================
    # Fields
    # =========================================================================

    module_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("modules.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key to modules table",
    )

    display_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Manual sort order within the module",
    )

    slug: Mapped[str] = mapped_column(
        String(100),
        unique=True,
        index=True,
        nullable=False,
        comment="URL-friendly identifier",
    )

    title: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Display title",
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Short summary",
    )

    content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Rich text/Markdown content",
    )

    clinical_pearls: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Expert tips and clinical pearls",
    )

    difficulty_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("difficulty_levels.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        index=True,
        comment="Foreign key to difficulty_levels",
    )

    estimated_time: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        comment="Estimated completion time in minutes",
    )

    status_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("content_statuses.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key to content_statuses",
    )

    is_featured: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Homepage highlight flag",
    )

    view_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Analytics counter",
    )

    like_count: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Engagement counter",
    )

    current_revision_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("topic_revisions.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        comment="FK to topic_revisions (latest version)",
    )

    submitted_for_review_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        comment="Review submission timestamp",
    )

    reviewed_by: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        comment="Foreign key to users (reviewer)",
    )

    reviewed_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        comment="Review timestamp",
    )

    review_notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Review feedback",
    )

    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        comment="Publication timestamp",
    )

    archived_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        comment="Archive timestamp",
    )

    created_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="Foreign key to users (author)",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    # Module relationship
    module: Mapped[Module] = relationship(
        "Module",
        backref="topics",
        lazy="select",
        doc="Module this topic belongs to",
    )

    # Difficulty level relationship
    difficulty: Mapped[DifficultyLevel | None] = relationship(
        "DifficultyLevel",
        backref="topics",
        lazy="select",
        doc="Difficulty level of this topic",
    )

    # Content status relationship
    status: Mapped[ContentStatus] = relationship(
        "ContentStatus",
        backref="topics",
        lazy="select",
        doc="Publishing status of this topic",
    )

    # Versioning relationship (TopicRevision not yet implemented)
    current_revision: Mapped[TopicRevision | None] = relationship(
        "TopicRevision",
        foreign_keys="Topic.current_revision_id",
        lazy="select",
        doc="Current version of this topic",
    )

    # References relationship
    references: Mapped[list[Reference]] = relationship(
        "Reference",
        back_populates="topic",
        lazy="select",
        doc="Scientific citations for this topic",
    )

    # Media relationship (via topic_media junction table)
    topic_media_items: Mapped[list] = relationship(
        "Media",
        secondary="topic_media",
        backref="topic_links",
        lazy="selectin",
        doc="Media files linked to this topic (ordered via junction table)",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        # Indexes
        Index("idx_topics_module_status", "module_id", "status_id"),
        Index("idx_topics_slug", "slug", unique=True),
        Index("idx_topics_difficulty", "difficulty_id"),
        Index("idx_topics_status", "status_id"),
        Index("idx_topics_featured", "is_featured", "status_id"),
        Index("idx_topics_created_by", "created_by"),
        # Table comment
        {"comment": "Core content unit for all educational modules"},
    )

    # =========================================================================
    # Methods
    # =========================================================================

    def __repr__(self) -> str:
        return f"<Topic(id={self.id}, slug='{self.slug}', title='{self.title}')>"

    @property
    def is_published(self) -> bool:
        """Check if topic is published.

        Returns:
            bool: True if published, False otherwise
        """
        return self.published_at is not None

    @property
    def is_draft(self) -> bool:
        """Check if topic is a draft.

        Returns:
            bool: True if draft (no published_at), False otherwise
        """
        return self.published_at is None and self.archived_at is None

    @property
    def is_archived(self) -> bool:
        """Check if topic is archived.

        Returns:
            bool: True if archived, False otherwise
        """
        return self.archived_at is not None
