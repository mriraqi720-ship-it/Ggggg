"""Repositories package for database access.

This package contains repository classes responsible for
database operations (CRUD) for each model.
"""

from src.repositories.admin_repository import AdminRepository
from src.repositories.user_repository import UserRepository

__all__ = [
    "AdminRepository",
    "UserRepository",
]
