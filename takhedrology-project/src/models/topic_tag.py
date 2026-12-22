"""Junction table for Topic and Tag relationship.

This module defines the many-to-many relationship between
Topic and Tag models.
"""

from sqlalchemy import Column, ForeignKey, Integer, Table

from src.core.database.base import Base

# Association table for Topic <-> Tag many-to-many relationship
topic_tags = Table(
    "topic_tags",
    Base.metadata,
    Column(
        "topic_id",
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to topics",
    ),
    Column(
        "tag_id",
        Integer,
        ForeignKey("tags.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to tags",
    ),
    comment="Junction table for topics and tags",
)
