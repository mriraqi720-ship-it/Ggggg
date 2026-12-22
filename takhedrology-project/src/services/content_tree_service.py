"""Service for the database-driven Content Node CMS.

Business logic for ContentNode tree management (sections, subsections, topics),
ContentNodeReferences, and topic media linking.  Media rows themselves are
managed through MediaRepository / MediaService via the shared ``media`` table.
"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from src.models.content_node import ContentNode
from src.repositories.content_node_repository import ContentNodeRepository
from src.repositories.media_repository import MediaRepository


class ContentTreeService:
    """Service layer above ContentNodeRepository."""

    def __init__(self, session: AsyncSession) -> None:
        self.session = session
        self.repo = ContentNodeRepository(session)
        self.media_repo = MediaRepository(session)

    # -- Sections ------------------------------------------------------------

    async def create_section(
        self, module_id: int, *, name: str, is_active: bool = True
    ) -> ContentNode:
        """Create a section (root node), normalized (stripped) title."""
        clean = name.strip()
        section = await self.repo.create_section(
            module_id=module_id, title=clean, is_active=is_active
        )
        await self.session.commit()
        return section

    async def get_sections(
        self, module_id: int, *, active_only: bool = False
    ) -> list[ContentNode]:
        """All root sections for a module ordered by display_order."""
        return await self.repo.get_roots(module_id, active_only=active_only)

    async def get_section(self, node_id: int) -> ContentNode | None:
        """Get a single section node with its children eagerly loaded."""
        return await self.repo.get_node(node_id)

    async def update_section(
        self,
        node_id: int,
        *,
        name: str | None = None,
        is_active: bool | None = None,
        display_order: int | None = None,
    ) -> bool:
        """Update a node's fields.  Returns True if changed."""
        kwargs: dict = {}
        if name is not None:
            kwargs["title"] = name.strip()
        if is_active is not None:
            kwargs["is_active"] = is_active
        if display_order is not None:
            kwargs["display_order"] = display_order
        if not kwargs:
            return False
        result = await self.repo.update_node(node_id, **kwargs)
        await self.session.commit()
        return result

    async def delete_section(self, node_id: int) -> bool:
        """Delete a section (cascades to descendants)."""
        result = await self.repo.delete_node(node_id)
        if result:
            await self.session.commit()
        return result

    # -- Subsections ---------------------------------------------------------

    async def create_subsection(
        self, module_id: int, parent_id: int, *, name: str, is_active: bool = True
    ) -> ContentNode:
        """Create a subsection node under *parent_id*."""
        clean = name.strip()
        subsection = await self.repo.create_subsection(
            module_id=module_id,
            parent_id=parent_id,
            title=clean,
            is_active=is_active,
        )
        await self.session.commit()
        return subsection

    # -- Topics --------------------------------------------------------------

    async def create_topic(
        self,
        module_id: int,
        parent_id: int,
        *,
        title: str,
        rich_text: str | None = None,
        is_published: bool = False,
        is_active: bool = True,
    ) -> ContentNode:
        """Create a topic within a parent container."""
        topic = await self.repo.create_topic(
            module_id=module_id,
            parent_id=parent_id,
            title=title.strip(),
            rich_text=rich_text,
            is_published=is_published,
            is_active=is_active,
        )
        await self.session.commit()
        return topic

    async def get_topic(self, topic_id: int) -> ContentNode | None:
        """Get a single topic with its section loaded."""
        return await self.repo.get_node(topic_id)

    async def get_topics(self, parent_id: int) -> list[ContentNode]:
        """All topics in a container ordered by display_order."""
        return await self.repo.get_topics(parent_id)

    async def get_visible_topics(self, parent_id: int) -> list[ContentNode]:
        """Published + active topics (what normal users see)."""
        return await self.repo.get_visible_children(parent_id)

    async def update_topic(
        self,
        topic_id: int,
        *,
        title: str | None = None,
        rich_text: str | None = None,
        is_published: bool | None = None,
        is_active: bool | None = None,
        display_order: int | None = None,
        parent_id: int | None = None,
    ) -> bool:
        """Update a topic's fields.  Returns True if changed."""
        kwargs: dict = {}
        if title is not None:
            kwargs["title"] = title.strip()
        if rich_text is not None:
            kwargs["rich_text"] = rich_text
        if is_published is not None:
            kwargs["is_published"] = is_published
        if is_active is not None:
            kwargs["is_active"] = is_active
        if display_order is not None:
            kwargs["display_order"] = display_order
        if parent_id is not None:
            kwargs["parent_id"] = parent_id
        if not kwargs:
            return False
        result = await self.repo.update_node(topic_id, **kwargs)
        await self.session.commit()
        return result

    async def delete_topic(self, topic_id: int) -> bool:
        """Delete a topic (references/media links cascade)."""
        result = await self.repo.delete_node(topic_id)
        if result:
            await self.session.commit()
        return result

    async def publish_topic(self, topic_id: int) -> bool:
        """Ensure a topic is Published (publish-on-first-content support).

        A Topic stays Draft during creation so an empty Topic is never exposed;
        once real content is added it must be published only on the first-content
        transition (see callers in ``tree_pending_message``). Explicit Draft
        choices made via the manual publish toggle are never overridden.

        Returns True when the topic was flipped to Published, False when it was
        missing, not a topic, or already published (no-op).
        """
        topic = await self.repo.get_node(topic_id)
        if not topic or topic.node_type != "topic" or topic.is_published:
            return False
        await self.repo.update_node(topic_id, is_published=True)
        await self.session.commit()
        return True

    # -- Pages (internal division of a Topic) --------------------------------

    async def create_page(
        self,
        topic_id: int,
        *,
        rich_text: str | None = None,
        is_active: bool = True,
    ):
        """Create a page inside a topic (appended at the end)."""
        page = await self.repo.create_page(
            topic_id, rich_text=rich_text, is_active=is_active
        )
        await self.session.commit()
        return page

    async def get_pages(self, topic_id: int, *, active_only: bool = False) -> list:
        """A topic's pages ordered by 0-based display_order."""
        return await self.repo.get_pages(topic_id, active_only=active_only)

    async def get_page(self, page_id: int):
        """Get a single page by ID, or ``None``."""
        return await self.repo.get_page(page_id)

    async def update_page(
        self,
        page_id: int,
        *,
        rich_text: str | None = None,
        is_active: bool | None = None,
    ) -> bool:
        """Update a page's fields.  Returns True if changed."""
        kwargs: dict = {}
        if rich_text is not None:
            kwargs["rich_text"] = rich_text
        if is_active is not None:
            kwargs["is_active"] = is_active
        if not kwargs:
            return False
        result = await self.repo.update_page(page_id, **kwargs)
        await self.session.commit()
        return result

    async def delete_page(self, page_id: int) -> bool:
        """Delete a page.  Returns True if deleted."""
        result = await self.repo.delete_page(page_id)
        if result:
            await self.session.commit()
        return result

    # -- Media ---------------------------------------------------------------

    async def link_media(
        self, topic_id: int, media_id: int, *, is_cover: bool = False
    ) -> None:
        """Attach a media item to a content node (appending to the end)."""
        media = await self.media_repo.get_media_by_id(media_id)
        if not media:
            raise ValueError("Media not found or inactive")
        count = len(await self.repo.get_media_for_topic(topic_id))
        await self.repo.link_media(
            topic_id, media_id, display_order=count, is_cover=is_cover
        )
        if is_cover:
            await self.repo.set_cover(topic_id, media_id)
        await self.session.commit()

    async def get_topic_media(self, topic_id: int) -> list:
        """Active media for a content node ordered by display_order."""
        return await self.repo.get_media_for_topic(topic_id)

    async def get_cover(self, topic_id: int):
        """Cover media for a content node, if any."""
        return await self.repo.get_cover_for_topic(topic_id)

    async def unlink_media(self, topic_id: int, media_id: int) -> None:
        """Remove a media↔node link."""
        await self.repo.unlink_media(topic_id, media_id)
        await self.session.commit()

    # -- References ----------------------------------------------------------

    async def add_reference(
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
    ) -> object:
        """Add a reference to a content node."""
        ref = await self.repo.create_reference(
            content_node_id=content_node_id,
            title=title.strip(),
            authors=authors,
            journal=journal,
            year=year,
            volume=volume,
            pages=pages,
            doi=doi,
            url=url,
        )
        await self.session.commit()
        return ref

    async def get_references(self, content_node_id: int) -> list:
        """References for a content node, ordered."""
        return await self.repo.get_references(content_node_id)

    async def get_reference(self, reference_id: int):
        """Get a single reference by ID, or ``None`` if it does not exist."""
        return await self.repo.get_reference(reference_id)

    async def delete_reference(self, reference_id: int) -> bool:
        """Delete a reference."""
        result = await self.repo.delete_reference(reference_id)
        if result:
            await self.session.commit()
        return result

    # -- Utilities -----------------------------------------------------------

    def format_reference(self, ref, index: int) -> str:
        """Format a reference as a numbered citation."""
        parts: list[str] = []
        parts.append(f"[{index}]")
        if ref.authors:
            parts.append(f"{ref.authors}.")
        parts.append(f"{ref.title}.")
        if ref.journal:
            journal_part = ref.journal
            if ref.year:
                journal_part += f"; {ref.year}"
            if ref.volume:
                journal_part += f"; {ref.volume}"
            if ref.pages:
                journal_part += f":{ref.pages}"
            parts.append(journal_part + ".")
        elif ref.year:
            parts.append(f"{ref.year}.")
        if ref.doi:
            parts.append(f"DOI: {ref.doi}")
        if ref.url:
            parts.append(ref.url)
        return " ".join(parts)

    async def get_node_path_parts(self, node_id: int) -> list[str]:
        """Return ancestor titles from root to this node (for breadcrumbs).

        The list starts at the section level and ends with the node itself,
        e.g. ``["Sections", "Subsection A", "Topic Title"]``.
        """
        path: list[str] = []
        node = await self.repo.get_node(node_id)
        if node is None:
            return path
        # Walk up from the current node to the root, collecting titles.
        current = node
        while current is not None:
            path.append(current.title)
            if current.parent_id is None:
                break
            current = await self.repo.get_node(current.parent_id)
        path.reverse()
        return path

    async def get_next_order(self, module_id: int, parent_id: int | None) -> int:
        """Return the next display_order for a new node within its parent."""
        return await self.repo.get_next_order(module_id, parent_id)

    async def count_children(self, parent_id: int) -> int:
        """Count all descendant nodes of *parent_id* (recursive)."""
        return await self.repo.count_children(parent_id)
