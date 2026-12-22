"""Junction table for TopicSection ↔ Media relationship (section-level images).

Each image belongs to exactly one section. Images from one section never
appear in another section. Rendered as a native Telegram album when a
section has multiple images.
"""

from sqlalchemy import Column, ForeignKey, Integer, Table, UniqueConstraint

from src.core.database.base import Base

section_media = Table(
    "section_media",
    Base.metadata,
    Column(
        "section_id",
        Integer,
        ForeignKey("topic_sections.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to topic_sections",
    ),
    Column(
        "media_id",
        Integer,
        ForeignKey("media.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to media",
    ),
    Column(
        "display_order",
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order of image within the section",
    ),
    UniqueConstraint("section_id", "media_id", name="uq_section_media"),
    comment="Junction table for section-level images (native album)",
)
