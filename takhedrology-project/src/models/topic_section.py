"""Topic Section model for modular content storage.

Each Topic can have multiple sections (e.g., General Info, Mechanism,
Indications, etc.) stored as flexible key-value pairs.
"""

from sqlalchemy import ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel


class TopicSection(BaseModel):
    """Flexible section storage for topics.

    Each row stores one section of a topic's content.
    The section_key identifies the section type (e.g., "general_info",
    "mechanism", "dosage"), and section_data holds the content as text.

    This allows each module to define its own sections without
    schema changes.
    """

    __tablename__ = "topic_sections"

    topic_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
        comment="Foreign key to topics table",
    )

    section_key: Mapped[str] = mapped_column(
        String(50),
        nullable=False,
        comment="Section identifier (e.g., general_info, mechanism)",
    )

    section_data: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Section content as text/Markdown",
    )

    # Relationships
    topic: Mapped["Topic"] = relationship(
        "Topic",
        backref="sections",
        lazy="select",
        doc="Topic this section belongs to",
    )

    __table_args__ = (
        UniqueConstraint("topic_id", "section_key", name="uq_topic_section"),
        Index("idx_topic_sections_topic", "topic_id"),
        Index("idx_topic_sections_key", "section_key"),
        {"comment": "Flexible section storage for topic content"},
    )

    def __repr__(self) -> str:
        return (
            f"<TopicSection(id={self.id}, topic_id={self.topic_id}, "
            f"key='{self.section_key}')>"
        )
