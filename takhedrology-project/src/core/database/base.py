"""Database base model for SQLAlchemy 2.x."""

from datetime import datetime

from sqlalchemy import DateTime, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Declarative base class for all SQLAlchemy models.

    This is the root base class that provides the declarative
    mapping system for SQLAlchemy 2.x.
    """

    pass


class BaseModel(Base):
    """Abstract base model with common fields.

    All application models should inherit from this class.
    Provides:
        - id: Primary key (auto-increment integer)
        - created_at: Record creation timestamp
        - updated_at: Last modification timestamp

    Note:
        This class is abstract and should not be instantiated directly.
        Use the __abstract__ = True flag to prevent table creation.
    """

    __abstract__ = True

    id: Mapped[int] = mapped_column(
        primary_key=True,
        autoincrement=True,
        comment="Unique identifier",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        comment="Record creation timestamp",
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        comment="Last modification timestamp",
    )

    def __repr__(self) -> str:
        """Return string representation of the model.

        Returns:
            str: String representation including class name and id
        """
        return f"<{self.__class__.__name__}(id={self.id})>"
