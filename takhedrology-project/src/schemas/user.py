"""Simple dataclass schemas for the User model.

Replaces the original Pydantic models with standard‑library dataclasses so the
application no longer depends on the heavy pydantic_core binary.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import Optional


@dataclass
class UserCreate:
    """Schema for creating a new user (used by UserService)."""

    telegram_id: int
    username: Optional[str] = None
    first_name: Optional[str] = None
    last_name: Optional[str] = None
    language_code: str = "en"


@dataclass
class UserResponse:
    """Schema for user response data (currently unused)."""

    id: int
    telegram_id: int
    username: Optional[str]
    first_name: Optional[str]
    last_name: Optional[str]
    language_code: str
    role_id: int
    is_active: bool
    joined_at: datetime
    last_seen_at: datetime
    created_at: datetime
    updated_at: datetime
