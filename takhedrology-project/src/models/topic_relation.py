"""Junction table for Topic relations.

This module defines the many-to-many self-referencing relationship
between Topic models for related content.
"""

from sqlalchemy import Column, ForeignKey, Integer, Table

from src.core.database.base import Base

# Association table for Topic <-> Topic relation relationship
topic_relations = Table(
    "topic_relations",
    Base.metadata,
    Column(
        "topic_id",
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Source topic",
    ),
    Column(
        "related_topic_id",
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Related topic",
    ),
    Column(
        "relation_type_id",
        Integer,
        ForeignKey("relation_types.id", ondelete="RESTRICT"),
        nullable=False,
        comment="Foreign key to relation_types",
    ),
    Column(
        "display_order",
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order",
    ),
    comment="Junction table for topic relations",
)
