"""Junction table for ContentNode ↔ Media.

Reuses the project's single ``media`` table (via MediaRepository/MediaService),
following the same schema as ``topic_media``/``section_media`` (ARCHITECTURE.md §9.2).
"""

from sqlalchemy import Boolean, Column, ForeignKey, Integer, Table

from src.core.database.base import Base

content_node_media = Table(
    "content_node_media",
    Base.metadata,
    Column(
        "content_node_id",
        Integer,
        ForeignKey("content_nodes.id", ondelete="CASCADE"),
        primary_key=True,
        comment="Foreign key to content_nodes",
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
        comment="Sort order within the topic",
    ),
    Column(
        "is_cover",
        Boolean,
        nullable=False,
        default=False,
        server_default="0",
        comment="Exactly one media item may be the cover image",
    ),
    comment="Junction table for content_nodes and media (reuses the media table)",
)
