"""Repository for DrugDetail database operations.

Handles CRUD for drug-specific pharmacological data.
Drugs-module only — never referenced by generic Topic code.
"""

from __future__ import annotations

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from src.models.drug_detail import DrugDetail


class DrugDetailRepository:
    """Repository for DrugDetail CRUD operations."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    async def get_by_topic_id(self, topic_id: int) -> DrugDetail | None:
        """Get drug detail for a topic."""
        result = await self.session.execute(
            select(DrugDetail).where(DrugDetail.topic_id == topic_id)
        )
        return result.scalar_one_or_none()

    async def create(
        self,
        topic_id: int,
        generic_name: str,
        trade_names: str | None = None,
        drug_class: str | None = None,
        route: str | None = None,
        pregnancy_category: str | None = None,
        controlled_drug: str | None = None,
        onset: str | None = None,
        duration: str | None = None,
        metabolism: str | None = None,
        elimination: str | None = None,
        half_life: str | None = None,
    ) -> DrugDetail:
        """Create a new drug detail."""
        detail = DrugDetail(
            topic_id=topic_id,
            generic_name=generic_name,
            trade_names=trade_names,
            drug_class=drug_class,
            route=route,
            pregnancy_category=pregnancy_category,
            controlled_drug=controlled_drug,
            onset=onset,
            duration=duration,
            metabolism=metabolism,
            elimination=elimination,
            half_life=half_life,
        )
        self.session.add(detail)
        await self.session.flush()
        return detail

    async def upsert(
        self,
        topic_id: int,
        generic_name: str,
        **kwargs,
    ) -> DrugDetail:
        """Create or update drug detail for a topic."""
        existing = await self.get_by_topic_id(topic_id)
        if existing:
            values = {"generic_name": generic_name, **kwargs}
            await self.session.execute(
                update(DrugDetail)
                .where(DrugDetail.topic_id == topic_id)
                .values(**values)
            )
            await self.session.flush()
            return await self.get_by_topic_id(topic_id)  # type: ignore
        return await self.create(topic_id, generic_name, **kwargs)

    async def delete_by_topic_id(self, topic_id: int) -> bool:
        """Delete drug detail for a topic."""
        existing = await self.get_by_topic_id(topic_id)
        if not existing:
            return False
        await self.session.delete(existing)
        return True
