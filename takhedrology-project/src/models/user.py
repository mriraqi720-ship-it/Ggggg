"""User model for Takhedrology bot.

This model represents Telegram users of the platform.
"""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel

if TYPE_CHECKING:
    from src.models.media import Media
    from src.models.topic import Topic
    from src.models.topic_revision import TopicRevision
    from src.models.user_role import UserRole


class User(BaseModel):
    """User model for Telegram bot users.

    Stores user information and provides relationships
    for content created by the user.

    Attributes:
        id: Primary key (inherited from BaseModel)
        telegram_id: Telegram user ID (unique)
        username: Telegram @username
        first_name: User's first name
        last_name: User's last name
        language_code: Language code (ISO 639-1)
        role_id: Foreign key to user_roles
        is_active: Active user flag
        joined_at: Registration timestamp
        last_seen_at: Last activity timestamp
        created_at: Record creation timestamp (inherited from BaseModel)
        updated_at: Last modification timestamp (inherited from BaseModel)
    """

    __tablename__ = "users"

    # =========================================================================
    # Fields
    # =========================================================================

    telegram_id: Mapped[int] = mapped_column(
        Integer,
        unique=True,
        nullable=False,
        comment="Telegram user ID",
    )

    username: Mapped[str | None] = mapped_column(
        String(32),
        unique=True,
        nullable=True,
        default=None,
        comment="Telegram @username",
    )

    first_name: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        default=None,
        comment="User's first name",
    )

    last_name: Mapped[str | None] = mapped_column(
        String(64),
        nullable=True,
        default=None,
        comment="User's last name",
    )

    language_code: Mapped[str] = mapped_column(
        String(5),
        nullable=False,
        default="en",
        server_default="en",
        comment="Language code (ISO 639-1)",
    )

    role_id: Mapped[int] = mapped_column(
        Integer,
        ForeignKey("user_roles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
        comment="Foreign key to user_roles",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Active user flag",
    )

    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        comment="Registration timestamp",
    )

    last_seen_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        comment="Last activity timestamp",
    )

    # =========================================================================
    # Relationships
    # =========================================================================

    # Role relationship
    role: Mapped[UserRole] = relationship(
        "UserRole",
        backref="users",
        lazy="select",
        doc="User's role",
    )

    # Content created by user
    created_topics: Mapped[list[Topic]] = relationship(
        "Topic",
        foreign_keys="Topic.created_by",
        backref="author",
        lazy="select",
        doc="Topics created by this user",
    )

    # Topic revisions by user
    topic_revisions: Mapped[list[TopicRevision]] = relationship(
        "TopicRevision",
        foreign_keys="TopicRevision.created_by",
        backref="author",
        lazy="select",
        doc="Topic revisions by this user",
    )

    # Media uploaded by user
    uploaded_media: Mapped[list[Media]] = relationship(
        "Media",
        foreign_keys="Media.uploaded_by",
        backref="uploader",
        lazy="select",
        doc="Media uploaded by this user",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        # Indexes
        Index("idx_users_telegram_id", "telegram_id", unique=True),
        Index("idx_users_username", "username", unique=True),
        Index("idx_users_role", "role_id"),
        Index("idx_users_active", "is_active"),
        Index("idx_users_language", "language_code"),
        # Table comment
        {"comment": "Telegram bot users"},
    )

    # =========================================================================
    # Methods
    # =========================================================================

    def __repr__(self) -> str:
        name = self.username or self.first_name or "Unknown"
        return f"<User(id={self.id}, telegram_id={self.telegram_id}, name='{name}')>"

    @property
    def full_name(self) -> str:
        """Get user's full name.

        Returns:
            str: Full name (first + last) or first name only
        """
        parts = [self.first_name, self.last_name]
        return " ".join(filter(None, parts)) or "Unknown"

    @property
    def display_name(self) -> str:
        """Get best display name.

        Returns:
            str: Username, full name, or "Unknown"
        """
        if self.username:
            return f"@{self.username}"
        return self.full_name

    @property
    def is_admin(self) -> bool:
        """Check if user is admin.

        Returns:
            bool: True if admin role, False otherwise
        """
        return self.role.name == "admin" if self.role else False

    @property
    def is_student(self) -> bool:
        """Check if user is student.

        Returns:
            bool: True if student role, False otherwise
        """
        return self.role.name == "student" if self.role else False
