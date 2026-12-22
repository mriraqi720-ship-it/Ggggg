"""User service for business logic."""

import logging

from sqlalchemy.ext.asyncio import AsyncSession

from src.config import settings
from src.models.user import User
from src.repositories.user_repository import UserRepository
from src.schemas.user import UserCreate

logger = logging.getLogger(__name__)


class UserService:
    """Service for User business logic.

    Handles user registration and authentication.
    """

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repository = UserRepository(session)

    async def get_or_create_user(
        self,
        telegram_id: int,
        username: str | None = None,
        first_name: str | None = None,
        last_name: str | None = None,
        language_code: str = "en",
    ) -> tuple[User, bool]:
        """Get existing user or create new one."""
        user = await self.repository.get_by_telegram_id(telegram_id)

        if user:
            await self.repository.update_last_seen(user)
            logger.info("User %s logged in", telegram_id)
            return user, False

        data = UserCreate(
            telegram_id=telegram_id,
            username=username,
            first_name=first_name,
            last_name=last_name,
            language_code=language_code,
        )

        # Assign admin role if telegram_id is in ADMIN_IDS, otherwise student
        if telegram_id in settings.admin_id_set:
            role = await self.repository.get_admin_role()
            if not role:
                logger.error("Admin role not found in database")
                raise ValueError("Admin role not found")
        else:
            role = await self.repository.get_student_role()
            if not role:
                logger.error("Student role not found in database")
                raise ValueError("Student role not found")

        user = await self.repository.create(data, role.id)
        await self.session.commit()
        # Re-fetch with role eager-loaded so properties like is_admin
        # do not trigger a lazy load outside the async context.
        refreshed = await self.repository.get_by_telegram_id(telegram_id)
        if refreshed is not None:
            user = refreshed
        logger.info("New user created: %s (role=%s)", telegram_id, role.name)
        return user, True

    async def sync_admin_role(self, user: User) -> bool:
        """Sync user role with ADMIN_IDS setting.

        If user's telegram_id is in ADMIN_IDS and they are not admin,
        upgrade them to admin. Returns True if role was changed.
        """
        if user.telegram_id in settings.admin_id_set:
            if not user.is_admin:
                admin_role = await self.repository.get_admin_role()
                if admin_role:
                    await self.repository.update_role(user, admin_role)
                    await self.session.commit()
                    logger.info("User %s promoted to admin", user.telegram_id)
                    return True
        else:
            if user.is_admin:
                student_role = await self.repository.get_student_role()
                if student_role:
                    await self.repository.update_role(user, student_role)
                    await self.session.commit()
                    logger.info("User %s demoted to student", user.telegram_id)
                    return True
        return False

    async def update_language(self, telegram_id: int, language_code: str) -> None:
        """Update a user's language preference."""
        user = await self.repository.get_by_telegram_id(telegram_id)
        if user:
            await self.repository.update_language(user, language_code)
            await self.session.commit()
            logger.info("User %s language updated to %s", telegram_id, language_code)
