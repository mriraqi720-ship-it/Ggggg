"""Junction table for Content ↔ Media relationship.

Generalized design: each content type (Topic, MCQ, Lecture, etc.)
gets its own junction table that follows this same schema.
The current implementation uses topic_media; future content types
will have mcq_media, lecture_media, etc. with identical columns.
"""

from sqlalchemy import Boolean, Column, ForeignKey, Integer, String, Table

from src.core.database.base import Base

topic_media = Table(
    "topic_media",
    Base.metadata,
    Column(
        "topic_id",
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to topics",
    ),
    Column(
        "media_id",
        Integer,
        ForeignKey("media.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to media",
    ),
    Column(
        "placement",
        String(20),
        nullable=False,
        default="inline",
        server_default="inline",
        comment="cover|inline|gallery|attachment",
    ),
    Column(
        "display_order",
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order within the content item",
    ),
    Column(
        "is_cover",
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Exactly one media item may be the cover image",
    ),
    comment="Junction table for topics and media (generalizable pattern)",
)
