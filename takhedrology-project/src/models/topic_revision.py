"""Topic Revision model for Takhedrology bot.

This model stores every version of a Topic for versioning and rollback.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic


class TopicRevision(BaseModel):
    """Topic revision model for content versioning.

    Stores complete history of topic content changes.
    Each revision belongs to exactly one Topic.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics table
        version_number: Sequential version number
        title: Version title
        subtitle: Version subtitle
        summary: Short summary
        content: Rich text/Markdown content
        learning_objectives: Learning goals
        key_points: Key takeaways
        clinical_pearls: Expert tips
        language: Content language code
        estimated_time: Study time in minutes
        change_summary: What changed in this version
        revision_notes: Internal revision notes
        created_by: Foreign key to users (author)
        is_current: Is this the current version?
        is_published: Was this version published?
        created_at: Record creation timestamp (inherited from BaseModel)
        updated_at: Last modification timestamp (inherited from BaseModel)
    """

    __tablename__ = "topic_revisions"

    # =========================================================================
    # Fields
    # =========================================================================

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="Foreign key to topics table",
    )

    version_number: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        comment="Sequential version number",
    )

    title: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Version title",
    )

    subtitle: Mapped[str | None] = mapped_column(
        String(300),
        nullable=True,
        default=None,
        comment="Version subtitle",
    )

    summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Short summary of this version",
    )

    content: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Rich text/Markdown content",
    )

    learning_objectives: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Learning goals for this version",
    )

    key_points: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Key takeaways",
    )

    clinical_pearls: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Expert tips and clinical pearls",
    )

    language: Mapped[str] = mapped_column(
        String(5),
        nullable=False,
        default="en",
        server_default="en",
        comment="Content language code (ISO 639-1)",
    )

    estimated_time: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        comment="Estimated study time in minutes",
    )

    change_summary: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="What changed in this version",
    )

    revision_notes: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Internal revision notes",
    )

    created_by: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        comment="Foreign key to users (author)",
    )

    is_current: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Is this the current version?",
    )

    is_published: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Was this version published?",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="revisions",
        foreign_keys="TopicRevision.topic_id",
        lazy="select",
        doc="Topic this revision belongs to",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        # Unique constraint: one current revision per topic (SQLite-specific partial index)
        Index(
            "idx_revisions_topic_current", "topic_id", "is_current",
            unique=True, sqlite_where=text("is_current = 1"),
        ),
        # Indexes
        Index("idx_revisions_topic", "topic_id"),
        Index("idx_revisions_version", "topic_id", "version_number"),
        Index("idx_revisions_created_by", "created_by"),
        Index("idx_revisions_language", "language"),
        # Table comment
        {"comment": "Content revisions for topic versioning"},
    )

    # =========================================================================
    # Methods
    # =========================================================================

    def __repr__(self) -> str:
        return (
            f"<TopicRevision(id={self.id}, topic_id={self.topic_id}, "
            f"version={self.version_number})>"
        )

    @property
    def is_first_version(self) -> bool:
        """Check if this is the first version.

        Returns:
            bool: True if version 1, False otherwise
        """
        return self.version_number == 1

    @property
    def can_rollback(self) -> bool:
        """Check if this revision can be rolled back to.

        Returns:
            bool: True if not the current version, False otherwise
        """
        return not self.is_current
