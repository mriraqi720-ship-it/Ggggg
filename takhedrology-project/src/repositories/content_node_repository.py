"""Repository for Content Node CMS database operations.

Handles CRUD for ContentNode tree, ContentNodeReferences and the
content_node_media junction table.  Media rows themselves live in the shared
``media`` table managed by MediaRepository/MediaService.
"""

from __future__ import annotations

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from src.models import Media
from src.models.content_node import ContentNode
from src.models.content_node_media import content_node_media
from src.models.content_node_page import ContentNodePage
from src.models.content_node_reference import ContentNodeReference


class ContentNodeRepository:
    """Repository for the database-driven Content Node CMS."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session

    # =========================================================================
    # Nodes — generic helpers
    # =========================================================================

    async def get_node(self, node_id: int) -> ContentNode | None:
        """Get a single node by ID."""
        result = await self.session.execute(
            select(ContentNode)
            .where(ContentNode.id == node_id)
            .options(selectinload(ContentNode.children))
        )
        return result.scalar_one_or_none()

    async def update_node(self, node_id: int, **kwargs) -> bool:
        """Update node fields. Returns True if updated."""
        result = await self.session.execute(
            update(ContentNode).where(ContentNode.id == node_id).values(**kwargs)
        )
        return result.rowcount > 0

    async def get_next_order(self, module_id: int, parent_id: int | None) -> int:
        """Return the next display_order for a new node within its parent."""
        stmt = select(func.max(ContentNode.display_order)).where(
            ContentNode.module_id == module_id,
            ContentNode.parent_id == parent_id,
        )
        result = await self.session.execute(stmt)
        max_order = result.scalar_one()
        return (max_order if max_order is not None else -1) + 1

    async def count_children(self, parent_id: int) -> int:
        """Count all descendant nodes of *parent_id* (recursive)."""
        topic_ids = await self._get_all_descendant_ids(parent_id)
        return len(topic_ids)

    async def _get_all_descendant_ids(self, parent_id: int) -> list[int]:
        """Recursively collect every descendant id under *parent_id*."""
        result = await self.session.execute(
            select(ContentNode.id).where(ContentNode.parent_id == parent_id)
        )
        child_ids = list(result.scalars().all())
        all_ids: list[int] = []
        for cid in child_ids:
            all_ids.append(cid)
            all_ids.extend(await self._get_all_descendant_ids(cid))
        return all_ids

    async def get_children(
        self, parent_id: int, *, active_only: bool = False,
    ) -> list[ContentNode]:
        """Get direct children of *parent_id* ordered by display_order."""
        stmt = (
            select(ContentNode)
            .where(ContentNode.parent_id == parent_id)
            .order_by(ContentNode.display_order, ContentNode.id)
        )
        if active_only:
            stmt = stmt.where(ContentNode.is_active.is_(True))
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_visible_children(self, parent_id: int) -> list[ContentNode]:
        """Get children visible to end-users.

        For topics: require both ``is_published`` and ``is_active``.
        For containers (section/subsection): only ``is_active`` is required.
        """
        all_children = await self.get_children(parent_id, active_only=True)
        visible: list[ContentNode] = []
        for child in all_children:
            if child.node_type == "topic":
                if child.is_published and child.is_active:
                    visible.append(child)
            else:
                visible.append(child)
        return visible

    # =========================================================================
    # Sections (root nodes)
    # =========================================================================

    async def create_section(
        self,
        *,
        module_id: int,
        title: str,
        is_active: bool = True,
        display_order: int | None = None,
    ) -> ContentNode:
        """Create a new root section node."""
        if display_order is None:
            display_order = await self.get_next_order(module_id, None)
        node = ContentNode(
            module_id=module_id,
            parent_id=None,
            node_type="section",
            title=title,
            is_active=is_active,
            display_order=display_order,
        )
        self.session.add(node)
        await self.session.flush()
        return node

    async def get_roots(
        self, module_id: int, *, active_only: bool = False,
    ) -> list[ContentNode]:
        """Return root sections for a module ordered by display_order."""
        stmt = (
            select(ContentNode)
            .where(
                ContentNode.module_id == module_id,
                ContentNode.node_type == "section",
                ContentNode.parent_id.is_(None),
            )
            .order_by(ContentNode.display_order, ContentNode.id)
        )
        if active_only:
            stmt = stmt.where(ContentNode.is_active.is_(True))
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_sections(self, module_id: int) -> list[ContentNode]:
        """All root sections for a module."""
        return await self.get_roots(module_id)

    async def get_subsections(self, module_id: int) -> list[ContentNode]:
        """All subsection containers for a module ordered by display_order."""
        stmt = (
            select(ContentNode)
            .where(
                ContentNode.module_id == module_id,
                ContentNode.node_type == "subsection",
            )
            .order_by(ContentNode.display_order, ContentNode.id)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def has_any_nodes(self, module_id: int) -> bool:
        """Return True if the module has any content_nodes at all."""
        result = await self.session.execute(
            select(func.count()).select_from(ContentNode).where(
                ContentNode.module_id == module_id,
            )
        )
        return (result.scalar_one() or 0) > 0

    async def is_descendant(self, ancestor_id: int, candidate_id: int) -> bool:
        """Return True if *candidate_id* is a (transitive) child of *ancestor_id*."""
        if ancestor_id == candidate_id:
            return True
        children = await self.get_children(ancestor_id)
        for child in children:
            if await self.is_descendant(child.id, candidate_id):
                return True
        return False

    # =========================================================================
    # Subsections (containers)
    # =========================================================================

    async def create_subsection(
        self,
        *,
        module_id: int,
        parent_id: int,
        title: str,
        is_active: bool = True,
        display_order: int | None = None,
    ) -> ContentNode:
        """Create a subsection node under *parent_id*."""
        if display_order is None:
            display_order = await self.get_next_order(module_id, parent_id)
        node = ContentNode(
            module_id=module_id,
            parent_id=parent_id,
            node_type="subsection",
            title=title,
            is_active=is_active,
            display_order=display_order,
        )
        self.session.add(node)
        await self.session.flush()
        return node

    # =========================================================================
    # Topics (leaf nodes)
    # =========================================================================

    async def create_topic(
        self,
        *,
        module_id: int,
        parent_id: int,
        title: str,
        rich_text: str | None = None,
        is_published: bool = False,
        is_active: bool = True,
        display_order: int | None = None,
    ) -> ContentNode:
        """Create a new topic node within a container."""
        if display_order is None:
            display_order = await self.get_next_order(module_id, parent_id)
        node = ContentNode(
            module_id=module_id,
            parent_id=parent_id,
            node_type="topic",
            title=title,
            rich_text=rich_text,
            is_published=is_published,
            is_active=is_active,
            display_order=display_order,
        )
        self.session.add(node)
        await self.session.flush()
        return node

    async def get_topics(
        self, parent_id: int, *, active_only: bool = False,
    ) -> list[ContentNode]:
        """Get all topics in a container ordered by display_order."""
        stmt = (
            select(ContentNode)
            .where(
                ContentNode.parent_id == parent_id,
                ContentNode.node_type == "topic",
            )
            .order_by(ContentNode.display_order, ContentNode.id)
        )
        if active_only:
            stmt = stmt.where(ContentNode.is_active.is_(True))
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    # =========================================================================
    # Delete (with recursive cascade)
    # =========================================================================

    async def delete_node(self, node_id: int) -> bool:
        """Delete a node and cascade to descendants/refs/media.

        If the node is a container (section/subsection) all descendant topic
        ids are collected recursively, their references and media links are
        removed, then the descendants themselves are deleted, and finally the
        node itself is removed.

        If the node is a topic its references and media links are deleted
        before the topic itself.
        """
        node = await self.get_node(node_id)
        if not node:
            return False

        if node.node_type in ("section", "subsection"):
            descendant_ids = await self._get_all_descendant_ids(node_id)
            if descendant_ids:
                await self.session.execute(
                    delete(ContentNodePage).where(
                        ContentNodePage.content_node_id.in_(descendant_ids)
                    )
                )
                await self.session.execute(
                    delete(ContentNodeReference).where(
                        ContentNodeReference.content_node_id.in_(descendant_ids)
                    )
                )
                await self.session.execute(
                    delete(content_node_media).where(
                        content_node_media.c.content_node_id.in_(descendant_ids)
                    )
                )
                await self.session.execute(
                    delete(ContentNode).where(ContentNode.id.in_(descendant_ids))
                )
        else:
            await self.session.execute(
                delete(ContentNodePage).where(
                    ContentNodePage.content_node_id == node_id
                )
            )
            await self.session.execute(
                delete(ContentNodeReference).where(
                    ContentNodeReference.content_node_id == node_id
                )
            )
            await self.session.execute(
                delete(content_node_media).where(
                    content_node_media.c.content_node_id == node_id
                )
            )

        await self.session.delete(node)
        return True

    # =========================================================================
    # Media (via content_node_media junction)
    # =========================================================================

    async def link_media(
        self,
        content_node_id: int,
        media_id: int,
        *,
        display_order: int = 0,
        is_cover: bool = False,
    ) -> None:
        """Link a media item to a content node, preserving per-node order."""
        await self.session.execute(
            content_node_media.insert().values(
                content_node_id=content_node_id,
                media_id=media_id,
                display_order=display_order,
                is_cover=is_cover,
            )
        )

    async def get_media_for_topic(self, content_node_id: int) -> list[Media]:
        """Get active media for a content node, ordered by display_order."""
        stmt = (
            select(Media)
            .join(content_node_media, Media.id == content_node_media.c.media_id)
            .where(content_node_media.c.content_node_id == content_node_id)
            .where(Media.is_active.is_(True))
            .order_by(content_node_media.c.display_order)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def get_cover_for_topic(self, content_node_id: int) -> Media | None:
        """Get the cover image for a content node, if one exists."""
        stmt = (
            select(Media)
            .join(content_node_media, Media.id == content_node_media.c.media_id)
            .where(content_node_media.c.content_node_id == content_node_id)
            .where(content_node_media.c.is_cover.is_(True))
            .where(Media.is_active.is_(True))
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def set_cover(self, content_node_id: int, media_id: int) -> None:
        """Set the cover for a content node, clearing any prior cover first."""
        await self.session.execute(
            update(content_node_media)
            .where(content_node_media.c.content_node_id == content_node_id)
            .values(is_cover=False)
        )
        await self.session.execute(
            update(content_node_media)
            .where(
                content_node_media.c.content_node_id == content_node_id,
                content_node_media.c.media_id == media_id,
            )
            .values(is_cover=True)
        )

    async def unlink_media(self, content_node_id: int, media_id: int) -> None:
        """Remove a media ↔ node link (does not delete the Media row)."""
        await self.session.execute(
            delete(content_node_media).where(
                content_node_media.c.content_node_id == content_node_id,
                content_node_media.c.media_id == media_id,
            )
        )

    # =========================================================================
    # References
    # =========================================================================

    async def create_reference(
        self,
        *,
        content_node_id: int,
        title: str,
        authors: str | None = None,
        journal: str | None = None,
        year: int | None = None,
        volume: str | None = None,
        pages: str | None = None,
        doi: str | None = None,
        url: str | None = None,
    ) -> ContentNodeReference:
        """Create a reference for a content node topic."""
        order = await self._get_next_reference_order(content_node_id)
        ref = ContentNodeReference(
            content_node_id=content_node_id,
            title=title,
            authors=authors,
            journal=journal,
            year=year,
            volume=volume,
            pages=pages,
            doi=doi,
            url=url,
            display_order=order,
        )
        self.session.add(ref)
        await self.session.flush()
        return ref

    async def get_references(self, content_node_id: int) -> list[ContentNodeReference]:
        """Get all references for a content node ordered by display_order."""
        result = await self.session.execute(
            select(ContentNodeReference)
            .where(ContentNodeReference.content_node_id == content_node_id)
            .order_by(ContentNodeReference.display_order, ContentNodeReference.id)
        )
        return list(result.scalars().all())

    async def get_reference(self, reference_id: int) -> ContentNodeReference | None:
        """Get a single reference by ID."""
        result = await self.session.execute(
            select(ContentNodeReference).where(ContentNodeReference.id == reference_id)
        )
        return result.scalar_one_or_none()

    async def _get_next_reference_order(self, content_node_id: int) -> int:
        """Return the next display_order for a new reference within a topic."""
        result = await self.session.execute(
            select(func.max(ContentNodeReference.display_order)).where(
                ContentNodeReference.content_node_id == content_node_id
            )
        )
        max_order = result.scalar_one()
        return (max_order if max_order is not None else -1) + 1

    async def update_reference(self, reference_id: int, **kwargs) -> bool:
        """Update reference fields. Returns True if updated."""
        result = await self.session.execute(
            update(ContentNodeReference)
            .where(ContentNodeReference.id == reference_id)
            .values(**kwargs)
        )
        return result.rowcount > 0

    async def delete_reference(self, reference_id: int) -> bool:
        """Delete a reference. Returns True if deleted."""
        ref = await self.get_reference(reference_id)
        if not ref:
            return False
        await self.session.delete(ref)
        return True

    async def delete_references_for_node(self, content_node_id: int) -> None:
        """Remove all references for a node (used on bulk clears)."""
        await self.session.execute(
            delete(ContentNodeReference).where(
                ContentNodeReference.content_node_id == content_node_id
            )
        )

    # =========================================================================
    # Pages
    # =========================================================================

    async def create_page(
        self,
        content_node_id: int,
        *,
        rich_text: str | None = None,
        is_active: bool = True,
    ) -> ContentNodePage:
        """Create a new page inside a topic (appended at the end)."""
        order = await self._get_next_page_order(content_node_id)
        page = ContentNodePage(
            content_node_id=content_node_id,
            rich_text=rich_text,
            is_active=is_active,
            display_order=order,
        )
        self.session.add(page)
        await self.session.flush()
        return page

    async def get_pages(
        self, content_node_id: int, *, active_only: bool = False
    ) -> list[ContentNodePage]:
        """Get a topic's pages ordered by 0-based display_order."""
        statement = (
            select(ContentNodePage)
            .where(ContentNodePage.content_node_id == content_node_id)
            .order_by(ContentNodePage.display_order, ContentNodePage.id)
        )
        if active_only:
            statement = statement.where(ContentNodePage.is_active.is_(True))
        result = await self.session.execute(statement)
        return list(result.scalars().all())

    async def get_page(self, page_id: int) -> ContentNodePage | None:
        """Get a single page by ID."""
        result = await self.session.execute(
            select(ContentNodePage).where(ContentNodePage.id == page_id)
        )
        return result.scalar_one_or_none()

    async def _get_next_page_order(self, content_node_id: int) -> int:
        """Return the next display_order for a new page within a topic."""
        result = await self.session.execute(
            select(func.max(ContentNodePage.display_order)).where(
                ContentNodePage.content_node_id == content_node_id
            )
        )
        max_order = result.scalar_one()
        return (max_order if max_order is not None else -1) + 1

    async def update_page(self, page_id: int, **kwargs) -> bool:
        """Update page fields. Returns True if updated."""
        result = await self.session.execute(
            update(ContentNodePage)
            .where(ContentNodePage.id == page_id)
            .values(**kwargs)
        )
        return result.rowcount > 0

    async def delete_page(self, page_id: int) -> bool:
        """Delete a page. Returns True if deleted."""
        page = await self.get_page(page_id)
        if not page:
            return False
        await self.session.delete(page)
        return True
