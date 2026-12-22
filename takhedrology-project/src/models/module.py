"""Module model for Takhedrology bot.

This model represents educational modules in the system.
Modules are hierarchical and can have parent-child relationships.
"""

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from src.core.database.base import BaseModel


class Module(BaseModel):
    """Module model for educational content organization.

    Stores module definitions with support for hierarchical
    structures through self-referencing parent_module_id.

    Attributes:
        id: Primary key (inherited from BaseModel)
        slug: URL-friendly identifier (unique)
        name: Internal code name (unique)
        display_name: Human-readable label
        description: Module explanation
        parent_module_id: Parent module for hierarchy (NULL = root)
        icon: UI icon identifier
        is_active: Enable/disable flag
        display_order: Sort order for display
        created_at: Record creation timestamp (inherited from BaseModel)
        updated_at: Last modification timestamp (inherited from BaseModel)

    Example:
        >>> module = Module(
        ...     slug="drugs",
        ...     name="drug",
        ...     display_name="Drugs & Pharmacology",
        ...     description="Comprehensive drug database"
        ... )
    """

    __tablename__ = "modules"

    # =========================================================================
    # Fields
    # =========================================================================

    slug: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        comment="URL-friendly identifier",
    )

    name: Mapped[str] = mapped_column(
        String(50),
        unique=True,
        nullable=False,
        comment="Internal code name",
    )

    display_name: Mapped[str] = mapped_column(
        String(100),
        nullable=False,
        comment="Human-readable label",
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Module explanation",
    )

    parent_module_id: Mapped[int | None] = mapped_column(
        Integer,
        ForeignKey("modules.id", ondelete="SET NULL"),
        nullable=True,
        default=None,
        comment="Parent module ID for hierarchy (NULL = root)",
    )

    icon: Mapped[str | None] = mapped_column(
        String(50),
        nullable=True,
        default=None,
        comment="UI icon identifier",
    )

    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default="1",
        comment="Enable/disable flag",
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

    # Self-referencing relationship for hierarchy
    parent: Mapped["Module | None"] = relationship(
        "Module",
        remote_side="Module.id",
        back_populates="children",
        foreign_keys="Module.parent_module_id",
        lazy="select",
        doc="Parent module in hierarchy",
    )

    children: Mapped[list["Module"]] = relationship(
        "Module",
        back_populates="parent",
        foreign_keys="Module.parent_module_id",
        lazy="select",
        doc="Child modules in hierarchy",
    )

    # =========================================================================
    # Table Constraints and Indexes
    # =========================================================================

    __table_args__ = (
        # Unique constraints
        CheckConstraint("LENGTH(slug) >= 1", name="ck_modules_slug_min_length"),
        CheckConstraint("LENGTH(name) >= 1", name="ck_modules_name_min_length"),
        CheckConstraint("LENGTH(display_name) >= 1", name="ck_modules_display_name_min_length"),
        # Indexes
        Index("idx_modules_slug", "slug", unique=True),
        Index("idx_modules_name", "name", unique=True),
        Index("idx_modules_parent", "parent_module_id"),
        Index("idx_modules_order", "parent_module_id", "display_order"),
        Index("idx_modules_active", "is_active"),
        # Table comment
        {"comment": "Educational module definitions"},
    )

    # =========================================================================
    # Methods
    # =========================================================================

    def __repr__(self) -> str:
        """Return string representation of the module.

        Returns:
            str: String representation including slug and display_name
        """
        return f"<Module(id={self.id}, slug='{self.slug}', name='{self.display_name}')>"

    @property
    def is_root(self) -> bool:
        """Check if this is a root module (no parent).

        Returns:
            bool: True if root module, False otherwise
        """
        return self.parent_module_id is None

    @property
    def has_children(self) -> bool:
        """Check if this module has child modules.

        Returns:
            bool: True if has children, False otherwise
        """
        return len(self.children) > 0
