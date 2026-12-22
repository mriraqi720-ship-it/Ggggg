"""Junction table for Topic and MCQ relationship.

This module defines the many-to-many relationship between
Topic and MCQ models.
"""

from sqlalchemy import Column, ForeignKey, Integer, Table

from src.core.database.base import Base

# Association table for Topic <-> MCQ many-to-many relationship
topic_mcqs = Table(
    "topic_mcqs",
    Base.metadata,
    Column(
        "topic_id",
        Integer,
        ForeignKey("topics.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to topics",
    ),
    Column(
        "question_id",
        Integer,
        ForeignKey("mcq_questions.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to mcq_questions",
    ),
    Column(
        "display_order",
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order",
    ),
    comment="Junction table for topics and MCQ questions",
)
