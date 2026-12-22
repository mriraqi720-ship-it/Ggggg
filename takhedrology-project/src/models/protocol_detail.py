"""ProtocolDetail model for Takhedrology bot.

This model stores clinical protocol data.
1:1 relationship with Topic.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Date, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic import Topic


class ProtocolDetail(BaseModel):
    """ProtocolDetail model for clinical protocol data.

    Stores detailed protocol information linked to a topic.

    Attributes:
        id: Primary key (inherited from BaseModel)
        topic_id: Foreign key to topics (PK, unique for 1:1)
        protocol_name: Protocol identifier
        version: Version number
        steps: Protocol steps
        decision_points: Branching logic
        evidence_level: Evidence grade
        last_reviewed: Last review date
    """

    __tablename__ = "protocol_details"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        comment="1:1 with topic",
    )

    protocol_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Protocol identifier",
    )

    version: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        default=None,
        comment="Version number",
    )

    steps: Mapped[str] = mapped_column(
        Text,
        nullable=False,
        comment="Protocol steps",
    )

    decision_points: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Branching logic",
    )

    evidence_level: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
        default=None,
        comment="Evidence grade",
    )

    last_reviewed: Mapped[str | None] = mapped_column(
        Date,
        nullable=True,
        default=None,
        comment="Last review date",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    topic: Mapped[Topic] = relationship(
        "Topic",
        backref="protocol_detail",
        lazy="select",
        doc="Associated topic",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        UniqueConstraint("topic_id", name="uq_protocol_detail_topic"),
        Index("idx_protocol_details_topic", "topic_id", unique=True),
        {"comment": "Clinical protocol data"},
    )

    def __repr__(self) -> str:
        return f"<ProtocolDetail(topic_id={self.topic_id}, name='{self.protocol_name}')>"
