"""Media model for Takhedrology bot.

This model provides unified media storage across all modules.
Supports images, videos, PDFs, and audio files.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.topic_revision import TopicRevision


class Media(BaseModel):
    """Media model for unified content storage.

    Single table serves all modules for media management.
    Supports multiple storage providers (S3, R2, local, Telegram).

    Attributes:
        id: Primary key (inherited from BaseModel)
        media_type: Type of media (image, video, pdf, audio)
        storage_path: Storage location path or URL
        file_name: Original filename
        mime_type: MIME type of the file
        file_size: Size in bytes
        title: Display title
        description: Detailed description
        caption: Short caption text
        alt_text: Alternative text for accessibility
        duration: Media duration (for video/audio)
        thumbnail_path: Thumbnail storage path
        source: Origin attribution
        language: Content language code
        uploaded_by: Foreign key to users
        is_active: Soft-delete flag
        display_order: Sort order
        created_at: Record creation timestamp (inherited from BaseModel)
        updated_at: Last modification timestamp (inherited from BaseModel)
    """

    __tablename__ = "media"

    # =========================================================================
    # Fields
    # =========================================================================

    media_type: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        index=True,
        comment="Type of media (image, video, pdf, audio)",
    )

    storage_path: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        comment="Storage location path or URL",
    )

    file_id: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        default=None,
        comment="Telegram file_id for re-sending the media without the local file",
    )

    file_name: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="Stored filename on disk",
    )

    original_filename: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="Original filename as uploaded by user",
    )

    mime_type: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        default=None,
        comment="MIME type of the file",
    )

    file_size: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        comment="File size in bytes",
    )

    title: Mapped[str] = mapped_column(
        String(200),
        nullable=False,
        comment="Display title",
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Detailed description",
    )

    caption: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="Short caption text",
    )

    alt_text: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        default=None,
        comment="Alternative text for accessibility",
    )

    duration: Mapped[str | None] = mapped_column(
        String(20),
        nullable=True,
        default=None,
        comment="Media duration (for video/audio)",
    )

    width: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        comment="Image/video width in pixels",
    )

    height: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        default=None,
        comment="Image/video height in pixels",
    )

    thumbnail_path: Mapped[str | None] = mapped_column(
        String(500),
        nullable=True,
        default=None,
        comment="Thumbnail storage path",
    )

    source: Mapped[str | None] = mapped_column(
        String(100),
        nullable=True,
        default=None,
        comment="Origin attribution",
    )

    language: Mapped[str] = mapped_column(
        String(5),
        nullable=False,
        default="en",
        server_default="en",
        comment="Content language code (ISO 639-1)",
    )

    uploaded_by: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        comment="Foreign key to users (uploader)",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Soft-delete flag",
    )

    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        comment="Timestamp when soft-deleted (null if active)",
    )

    display_order: Mapped[int] = mapped_column(
        Integer,
        nullable=False,
        default=0,
        server_default="0",
        comment="Sort order for display",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    # Many-to-many with TopicRevision
    topic_revisions: Mapped[list[TopicRevision]] = relationship(
        "TopicRevision",
        secondary="topic_revision_media",
        backref="media",
        lazy="select",
        doc="Topic revisions this media is attached to",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        # Indexes
        Index("idx_media_type", "media_type"),
        Index("idx_media_language", "language"),
        Index("idx_media_uploaded_by", "uploaded_by"),
        Index("idx_media_active", "is_active"),
        Index("idx_media_order", "display_order"),
        Index("idx_media_type_active", "media_type", "is_active"),
        # Table comment
        {"comment": "Unified media storage for all modules"},
    )

    # =========================================================================
    # Methods
    # =========================================================================

    def __repr__(self) -> str:
        return f"<Media(id={self.id}, type='{self.media_type}', title='{self.title}')>"

    @property
    def is_image(self) -> bool:
        """Check if this is an image media.

        Returns:
            bool: True if image, False otherwise
        """
        return self.media_type == "image"

    @property
    def is_video(self) -> bool:
        """Check if this is a video media.

        Returns:
            bool: True if video, False otherwise
        """
        return self.media_type == "video"

    @property
    def is_pdf(self) -> bool:
        """Check if this is a PDF media.

        Returns:
            bool: True if PDF, False otherwise
        """
        return self.media_type == "pdf"

    @property
    def is_audio(self) -> bool:
        """Check if this is an audio media.

        Returns:
            bool: True if audio, False otherwise
        """
        return self.media_type == "audio"

    @property
    def has_thumbnail(self) -> bool:
        """Check if this media has a thumbnail.

        Returns:
            bool: True if has thumbnail, False otherwise
        """
        return self.thumbnail_path is not None

    @property
    def file_size_display(self) -> str:
        """Get human-readable file size.

        Returns:
            str: Formatted file size (e.g., "1.5 MB")
        """
        if self.file_size is None:
            return "Unknown"

        size: float = self.file_size
        for unit in ["B", "KB", "MB", "GB"]:
            if size < 1024:
                return f"{size:.1f} {unit}"
            size /= 1024
        return f"{size:.1f} TB"
