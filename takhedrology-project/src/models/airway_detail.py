"""AirwayDetail model for Takhedrology bot.

This model stores airway management technique data.
1:1 relationship with Topic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic


class AirwayDetail(BaseModel):
    """AirwayDetail model for airway management technique data.

    Stores detailed airway information linked to a topic.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics (PK, unique for 1:1)
        technique_name: Technique identifier
        equipment: Required equipment
        steps: Procedure steps
        indications: When to use
        contraindications: When to avoid
        complications: Potential issues
        tips: Clinical pearls
    """

    __tablename__ = "airway_details"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="1:1 with topic",
    )

    technique_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Technique identifier",
    )

    equipment: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Required equipment",
    )

    steps: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Procedure steps",
    )

    indications: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="When to use",
    )

    contraindications: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="When to avoid",
    )

    complications: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Potential issues",
    )

    tips: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Clinical pearls",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="airway_detail",
        lazy="select",
        doc="Associated topic",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        UniqueConstraint("topic_id", name="uq_airway_detail_topic"),
        Index("idx_airway_details_topic", "topic_id", unique=True),
        {"comment": "Airway management technique data"},
    )

    def __repr__(self) -> str:
        return f"<AirwayDetail(topic_id={self.topic_id}, name='{self.technique_name}')>"
