"""ClinicalNote model for Takhedrology bot.

This model stores user-generated clinical notes.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic
    from src.models.user import User


class ClinicalNote(BaseModel):
    """ClinicalNote model for user-generated clinical notes.

    Stores user notes linked to topics. Separate from editorial
    clinical_pearls in topics table.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics
        user_id: Foreign key to users
        title: Note title
        content: Note body
        is_public: Share with others flag
    """

    __tablename__ = "clinical_notes"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Associated topic",
    )

    user_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Note author",
    )

    title: Mapped[str | None] = mapped_column(
        String(200),
        nullable=True,
        default=None,
        comment="Note title",
    )

    content: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Note body",
    )

    is_public: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Share with others",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="clinical_notes",
        lazy="select",
        doc="Associated topic",
    )

    user: Mapped[User] = relationship(
        "User",
        backref="clinical_notes",
        lazy="select",
        doc="Note author",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        Index("idx_clinical_notes_topic", "topic_id"),
        Index("idx_clinical_notes_user", "user_id"),
        Index("idx_clinical_notes_public", "is_public"),
        {"comment": "User-generated clinical notes"},
    )

    def __repr__(self) -> str:
        return f"<ClinicalNote(id={self.id}, title='{self.title}')>"
