"""Junction table for Media and TopicRevision relationship.

This module defines the many-to-many relationship between
Media and TopicRevision models.
"""

from sqlalchemy import Column, ForeignKey, Integer, Table

from src.core.database.base import Base

# Association table for Media <-> TopicRevision many-to-many relationship
topic_revision_media = Table(
    "topic_revision_media",
    Base.metadata,
    Column(
        "topic_revision_id",
        Integer,
        ForeignKey("topic_revisions.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to topic_revisions",
    ),
    Column(
        "media_id",
        Integer,
        ForeignKey("media.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to media",
    ),
    comment="Junction table for topic revisions and media",
)
