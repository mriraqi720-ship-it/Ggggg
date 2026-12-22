"""Junction table for Topic prerequisites.

This module defines the many-to-many self-referencing relationship
between Topic models for learning paths.
"""

from sqlalchemy import Boolean, Column, ForeignKey, Integer, Table

from src.core.database.base import Base

# Association table for Topic <-> Topic prerequisite relationship
topic_prerequisites = Table(
    "topic_prerequisites",
    Base.metadata,
    Column(
        "topic_id",
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Topic requiring prerequisite",
    ),
    Column(
        "prerequisite_id",
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Required topic",
    ),
    Column(
        "is_mandatory",
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Required or recommended",
    ),
    Column(
        "display_order",
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order",
    ),
    comment="Junction table for topic prerequisites (learning paths)",
)
