"""LectureDetail model for Takhedrology bot.

This model stores educational lecture data.
1:1 relationship with Topic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic


class LectureDetail(BaseModel):
    """LectureDetail model for educational lecture data.

    Stores detailed lecture information linked to a topic.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics (PK, unique for 1:1)
        slides_url: Presentation link
        speaker: Presenter name
        duration_minutes: Length
        level: Year level
        transcript: Full transcript
    """

    __tablename__ = "lecture_details"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="1:1 with topic",
    )

    slides_url: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        default=None,
        comment="Presentation link",
    )

    speaker: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        default=None,
        comment="Presenter name",
    )

    duration_minutes: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        comment="Length in minutes",
    )

    level: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="Year level",
    )

    transcript: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Full transcript",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="lecture_detail",
        lazy="select",
        doc="Associated topic",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        UniqueConstraint("topic_id", name="uq_lecture_detail_topic"),
        Index("idx_lecture_details_topic", "topic_id", unique=True),
        {"comment": "Educational lecture data"},
    )

    def __repr__(self) -> str:
        return f"<LectureDetail(topic_id={self.topic_id}, speaker='{self.speaker}')>"
