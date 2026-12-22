"""User repository for database operations."""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models.user import User
from src.models.user_role import UserRole
from src.schemas.user import UserCreate


class UserRepository:
    """Repository for User database operations.

    Handles all database interactions for the User model.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_telegram_id(self, telegram_id: int) -> User | None:
        """Get user by Telegram ID.

        Args:
            telegram_id: Telegram user ID

        Returns:
            User instance or None if not found
        """
        stmt = (
            select(User)
            .where(User.telegram_id == telegram_id)
            .options(selectinload(User.role))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def create(self, data: UserCreate, role_id: int) -> User:
        """Create a new user.

        Args:
            data: User creation data
            role_id: Role ID to assign

        Returns:
            Created User instance
        """
        now = datetime.now(UTC)
        user = User(
            telegram_id=data.telegram_id,
            username=data.username,
            first_name=data.first_name,
            last_name=data.last_name,
            language_code=data.language_code,
            role_id=role_id,
            is_active=True,
            joined_at=now,
            last_seen_at=now,
        )
        self.session.add(user)
        await self.session.flush()
        return user

    async def update_last_seen(self, user: User) -> User:
        """Update user's last seen timestamp.

        Args:
            user: User instance to update

        Returns:
            Updated User instance
        """
        user.last_seen_at = datetime.now(UTC)
        await self.session.flush()
        return user

    async def update_language(self, user: User, language_code: str) -> User:
        """Update user's language preference.

        Args:
            user: User instance to update
            language_code: New language code (e.g. "en", "ar")

        Returns:
            Updated User instance
        """
        user.language_code = language_code
        await self.session.flush()
        return user

    async def get_student_role(self) -> UserRole | None:
        """Get the student role."""
        stmt = select(UserRole).where(UserRole.name == "student")
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_admin_role(self) -> UserRole | None:
        """Get the admin role."""
        stmt = select(UserRole).where(UserRole.name == "admin")
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def update_role(self, user: User, role: UserRole) -> User:
        """Update a user's role."""
        user.role_id = role.id
        await self.session.flush()
        return user

    async def list_users(self, limit: int = 50, offset: int = 0) -> list[User]:
        """List users ordered by most recent first seen."""
        stmt = (
            select(User)
            .options(selectinload(User.role))
            .order_by(User.joined_at.desc(), User.id.desc())
            .limit(limit)
            .offset(offset)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def search_users(self, query: str, limit: int = 20) -> list[User]:
        """Search users by telegram id, username, or name."""
        q = f"%{query}%"
        stmt = (
            select(User)
            .options(selectinload(User.role))
            .where(
                User.telegram_id.cast(str).ilike(q)
                | User.username.ilike(q)
                | User.first_name.ilike(q)
                | User.last_name.ilike(q)
            )
            .order_by(User.joined_at.desc())
            .limit(limit)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())
