"""Generic Content Tree CMS handlers.

Implements the database-driven generic Content Node tree:

* User flow: root sections → containers (sections/subsections) → topics →
  rich content → references.
* Admin flow (Admin → System → Content Tree): add/manage sections,
  subsections and topics with draft/published status, enable/disable,
  rich text, per-node references, and media linking (reusing the shared
  ``media`` table via ``content_node_media``).

The admin flow is a stateless callback-driven UI with pending text-entry state
tracked in ``context.user_data["tree_pending"]`` (see src.states.tree). Every
tree is scoped to a module (``user_data["tree_module_id"]``).
"""

from __future__ import annotations

import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

import src.core.database.engine as database_engine
from src.handlers.content_editing import build_content_edit_prompt
from src.i18n import Keys, t
from src.keyboards.main_menu import get_main_menu_keyboard
from src.keyboards.tree import (
    get_tree_admin_confirm_keyboard,
    get_tree_admin_main_keyboard,
    get_tree_admin_node_keyboard,
    get_tree_admin_nodes_keyboard,
    get_tree_admin_page_keyboard,
    get_tree_admin_page_seed_keyboard,
    get_tree_admin_pages_keyboard,
    get_tree_admin_refs_keyboard,
    get_tree_children_keyboard,
    get_tree_page_keyboard,
    get_tree_pages_menu_keyboard,
    get_tree_references_keyboard,
    get_tree_sections_keyboard,
    get_tree_topic_view_keyboard,
)
from src.repositories.content_node_repository import ContentNodeRepository
from src.services.content_tree_service import ContentTreeService
from src.states.tree import TreePending
from src.utils.content import capture_content, render_stored_content
from src.utils.messaging import edit_or_resend_text
from src.utils.text_formatter import TextFormatter

logger = logging.getLogger(__name__)

_CANCEL = "/cancel"

# A node id of 0 means "module root" — used by the admin keyboards to denote
# the root sections list (as opposed to a real node id).
_ROOT_ID = 0


def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("language_code", "en")


def _get_admin_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("language_code", "ar")


def _tr_bool(value: bool, lang: str) -> str:
    return "\u2705" if value else "\u26d4"


def _strip_md(text: str) -> str:
    return (text or "").strip().rstrip(".")


def _clear_tree_delete_ctx(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Clear any pending (unconfirmed) tree node/reference deletion state."""
    context.user_data.pop("tree_del_ctx", None)


def _clear_tree_pending(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Reset all pending tree admin text-entry state."""
    context.user_data.pop("tree_pending", None)
    context.user_data.pop("tree_target_id", None)
    context.user_data.pop("tree_draft_id", None)
    context.user_data.pop("tree_draft_ref", None)
    context.user_data.pop("tree_ref_topic_id", None)
    context.user_data.pop("tree_page_topic_id", None)
    _clear_tree_delete_ctx(context)


def _get_tree_module_id(context: ContextTypes.DEFAULT_TYPE) -> int | None:
    """Return the module_id context for the tree admin panel."""
    return context.user_data.get("tree_module_id")


async def _ensure_tree_module(context: ContextTypes.DEFAULT_TYPE) -> int | None:
    """Resolve the admin tree module, falling back to the curated default.

    The generic ``treeadmin`` entry point carries no module slug, so when the
    user_data context is unset we resolve the default (airway) module.
    """
    module_id = _get_tree_module_id(context)
    if module_id is not None:
        return module_id
    from sqlalchemy import select

    from src.models.module import Module

    async with database_engine.async_session_factory() as session:
        result = await session.execute(select(Module).where(Module.slug == "airway"))
        module = result.scalar_one_or_none()
    if module:
        context.user_data["tree_module_id"] = module.id
        return module.id
    return None


# ══════════════════════════════════════════════════════════════════
# User flow
# ══════════════════════════════════════════════════════════════════


async def _resolve_module_id(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    module_id: int | None,
) -> int | None:
    """Return a module_id, resolving it from the callback data when needed.

    ``module_id`` is preferred when passed explicitly; otherwise the module
    slug carried in the ``module:<slug>`` callback data is looked up.
    """
    if module_id is not None:
        context.user_data["tree_module_id"] = module_id
        return module_id

    query = update.callback_query
    if not query or not query.data:
        return context.user_data.get("tree_module_id")

    if query.data.startswith("module:"):
        slug = query.data.replace("module:", "").strip()
        if slug:
            from src.models.module import Module
            from sqlalchemy import select

            async with database_engine.async_session_factory() as session:
                result = await session.execute(
                    select(Module).where(Module.slug == slug)
                )
                module = result.scalar_one_or_none()
            if module:
                context.user_data["tree_module_id"] = module.id
                return module.id

    return context.user_data.get("tree_module_id")


async def tree_user_entry(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    module_id: int | None = None,
) -> None:
    """Handle 'module:<slug>' (tree-backed) — show root sections."""
    query = update.callback_query
    if not query or not query.from_user:
        return

    await query.answer()
    lang = _get_user_lang(context)

    resolved = await _resolve_module_id(update, context, module_id)
    if resolved is None:
        await edit_or_resend_text(
            query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
            parse_mode="Markdown", reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return

    context.user_data["tree_parent_stack"] = []
    context.user_data.pop("tree_view_topic_parent", None)

    await _show_root_sections(query, context, resolved)


async def _show_root_sections(
    query, context: ContextTypes.DEFAULT_TYPE, module_id: int
) -> None:
    """Render the root section list for a module (resets back navigation)."""
    lang = _get_user_lang(context)
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        sections = await service.get_sections(module_id, active_only=True)

    if not sections:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_USER_EMPTY, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return

    text = t(Keys.TREE_USER_TITLE, lang=lang, name="")
    await edit_or_resend_text(
        query, context, text, parse_mode="Markdown",
        reply_markup=get_tree_sections_keyboard(sections, module_id, lang=lang),
    )


async def tree_sections_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.home:<module_id>' — back to the root section list."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    try:
        module_id = int(query.data.replace("tree.home:", "").split(":")[0])
    except ValueError:
        return
    await tree_user_entry(update, context, module_id)


async def _build_parent_stack(
    service: ContentTreeService, container_id: int
) -> list[tuple[int, str]]:
    """Return the ancestor chain of *container_id* as (id, title) tuples.

    The list is ordered root-first and includes the container itself, so the
    last element is the container whose children are currently displayed.
    """
    path: list[tuple[int, str]] = []
    node = await service.repo.get_node(container_id)
    while node is not None:
        path.append((node.id, node.title))
        if node.parent_id is None:
            break
        node = await service.repo.get_node(node.parent_id)
    path.reverse()
    return path


async def _render_children_view(
    query, context: ContextTypes.DEFAULT_TYPE, container_id: int
) -> None:
    """Render the visible children of a container (user flow)."""
    lang = _get_user_lang(context)
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        container = await service.get_section(container_id)
        if not container or not container.is_active:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_main_menu_keyboard(lang=lang),
            )
            return
        children = await service.repo.get_visible_children(container_id)

    context.user_data["tree_parent_stack"] = await _build_parent_stack(
        service, container_id
    )
    context.user_data.pop("tree_view_topic_parent", None)

    if not children:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_USER_TOPICS_EMPTY, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_tree_children_keyboard(children, container_id, lang=lang),
        )
        return

    text = f"<b>{TextFormatter.escape(container.title)}</b>"
    await edit_or_resend_text(
        query,
        context,
        text,
        parse_mode="HTML",
        reply_markup=get_tree_children_keyboard(children, container_id, lang=lang),
    )


async def tree_nodes_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.sec.nodes:<node_id>' — show the children of a container."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    try:
        node_id = int(query.data.replace("tree.sec.nodes:", "").split(":")[0])
    except ValueError:
        return
    if node_id == _ROOT_ID:
        module_id = _get_tree_module_id(context)
        if module_id is None:
            return
        await _show_root_sections(query, context, module_id)
        return
    await _render_children_view(query, context, node_id)


async def tree_sec_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.sec_back' — go back to the previous container.

    Uses ``user_data["tree_parent_stack"]`` (a list of (parent_id, title)
    tuples maintained as the user navigates deeper through the tree).
    """
    query = update.callback_query
    if not query or not query.from_user:
        return
    await query.answer()

    topic_parent = context.user_data.get("tree_view_topic_parent")
    if topic_parent is not None:
        # Coming back from a topic — re-render its parent's children without
        # leaving the parent container.
        context.user_data.pop("tree_view_topic_parent", None)
        await _render_children_view(query, context, topic_parent)
        return

    stack = context.user_data.get("tree_parent_stack") or []
    if not stack:
        module_id = _get_tree_module_id(context)
        if module_id is None:
            return
        await _show_root_sections(query, context, module_id)
        return

    context.user_data["tree_parent_stack"] = stack[:-1]
    if len(stack) == 1:
        module_id = _get_tree_module_id(context)
        if module_id is None:
            return
        await _show_root_sections(query, context, module_id)
    else:
        parent_id = stack[-2][0]
        await _render_children_view(query, context, parent_id)


async def tree_topic_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.topic.view:<node_id>' — show the topic content + refs button.

    Topics with internal pages open on [Page 1]; topics without pages render
    their legacy single-page content exactly as before.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_user_lang(context)
    try:
        topic_id = int(query.data.replace("tree.topic.view:", "").split(":")[0])
    except ValueError:
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        topic = await service.get_topic(topic_id)
        if not topic or not topic.is_published or not topic.is_active:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_main_menu_keyboard(lang=lang),
            )
            return
        refs = await service.get_references(topic_id)
        media = await service.get_topic_media(topic_id)
        pages = await service.get_pages(topic_id, active_only=True)

    context.user_data["tree_view_topic_parent"] = topic.parent_id

    if pages:
        await _render_page_view(query, context, topic, pages, 0, refs, media)
        return

    image_count = sum(1 for m in media if getattr(m, "is_image", False))
    text = f"<b>{TextFormatter.escape(topic.title)}</b>"
    if topic.rich_text:
        body = render_stored_content(topic.rich_text)
        text += "\n\n" + body

    is_admin = False
    if query.from_user and query.from_user.id:
        is_admin = await _is_admin()(query.from_user.id)

    await edit_or_resend_text(
        query, context, text, parse_mode="HTML",
        reply_markup=get_tree_topic_view_keyboard(
            topic_id, bool(refs), image_count=image_count, lang=lang,
            is_admin=is_admin,
        ),
    )


async def _load_topic_view_data(topic_id: int):
    """Return ``(topic, pages, refs, media)`` for a publishable topic."""
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        topic = await service.get_topic(topic_id)
        if not topic or not topic.is_published or not topic.is_active:
            return None
        pages = await service.get_pages(topic_id, active_only=True)
        refs = await service.get_references(topic_id)
        media = await service.get_topic_media(topic_id)
    return topic, pages, refs, media


async def _render_page_view(
    query, context: ContextTypes.DEFAULT_TYPE, topic, pages: list, index: int, refs, media
) -> None:
    """Render one page of a multi-page topic, replacing the current message."""
    lang = _get_user_lang(context)
    page = pages[index]
    image_count = sum(1 for m in media if getattr(m, "is_image", False))

    text = f"<b>{TextFormatter.escape(topic.title)}</b>\n"
    text += TextFormatter.escape(t(Keys.TREE_USER_PAGE_LABEL, lang=lang, n=index + 1))
    if page.rich_text:
        text += "\n\n" + render_stored_content(page.rich_text)

    context.user_data["tree_view_topic_parent"] = topic.parent_id
    context.user_data["tree_page_ctx"] = (topic.id, page.id)

    is_admin = False
    if query.from_user and query.from_user.id:
        is_admin = await _is_admin()(query.from_user.id)

    await edit_or_resend_text(
        query, context, text, parse_mode="HTML",
        reply_markup=get_tree_page_keyboard(
            topic_id=topic.id,
            page_id=page.id,
            has_prev=index > 0,
            has_next=index < len(pages) - 1,
            total=len(pages),
            has_references=bool(refs),
            image_count=image_count,
            is_admin=is_admin,
            lang=lang,
        ),
    )


async def _show_topic_page(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    topic_id: int,
    page_id: int | None,
) -> None:
    """Render the requested page of a topic (defaults to [Page 1])."""
    query = update.callback_query
    lang = _get_user_lang(context)
    data = await _load_topic_view_data(topic_id)
    if data is None:
        await edit_or_resend_text(
            query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
            parse_mode="Markdown", reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return
    topic, pages, refs, media = data
    if not pages:
        await tree_topic_view_callback(update, context)
        return
    index = 0
    if page_id is not None:
        for i, page in enumerate(pages):
            if page.id == page_id:
                index = i
                break
    await _render_page_view(query, context, topic, pages, index, refs, media)


async def tree_page_view_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.page.view:<topic_id>:<page_id>' — open a specific page."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    try:
        topic_id, page_id = (
            int(val) for val in query.data.replace("tree.page.view:", "").split(":")
        )
    except ValueError:
        return
    await _show_topic_page(update, context, topic_id, page_id)


async def tree_page_next_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.page.next:<topic_id>:<page_id>' — flip to the next page."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    try:
        topic_id, page_id = (
            int(val) for val in query.data.replace("tree.page.next:", "").split(":")
        )
    except ValueError:
        return
    data = await _load_topic_view_data(topic_id)
    if data is None:
        return
    topic, pages, refs, media = data
    current = next((i for i, p in enumerate(pages) if p.id == page_id), None)
    if current is None:
        return
    await _render_page_view(query, context, topic, pages, min(current + 1, len(pages) - 1), refs, media)


async def tree_page_prev_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.page.prev:<topic_id>:<page_id>' — flip to the previous page."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    try:
        topic_id, page_id = (
            int(val) for val in query.data.replace("tree.page.prev:", "").split(":")
        )
    except ValueError:
        return
    data = await _load_topic_view_data(topic_id)
    if data is None:
        return
    topic, pages, refs, media = data
    current = next((i for i, p in enumerate(pages) if p.id == page_id), None)
    if current is None:
        return
    await _render_page_view(query, context, topic, pages, max(current - 1, 0), refs, media)


async def tree_page_menu_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.page.menu:<topic_id>' — show the jump-to-page grid."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_user_lang(context)
    try:
        topic_id = int(query.data.replace("tree.page.menu:", "").split(":")[0])
    except ValueError:
        return

    data = await _load_topic_view_data(topic_id)
    if data is None:
        await edit_or_resend_text(
            query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
            parse_mode="Markdown", reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return
    topic, pages, refs, media = data
    if not pages:
        await tree_topic_view_callback(update, context)
        return

    context.user_data["tree_view_topic_parent"] = topic.parent_id
    back_page_id = None
    ctx = context.user_data.get("tree_page_ctx")
    if ctx and ctx[0] == topic.id:
        back_page_id = ctx[1]
    text = t(Keys.TREE_USER_PAGES_TITLE, lang=lang, title=topic.title)
    await edit_or_resend_text(
        query, context, text, parse_mode="Markdown",
        reply_markup=get_tree_pages_menu_keyboard(topic.id, pages, back_page_id, lang=lang),
    )


async def tree_refs_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'tree.refs:<node_id>' — show references below the topic content."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_user_lang(context)
    try:
        topic_id = int(query.data.replace("tree.refs:", "").split(":")[0])
    except ValueError:
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        refs = await service.get_references(topic_id)

    if not refs:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_USER_REFS_EMPTY, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_tree_references_keyboard(topic_id, lang=lang),
        )
        return

    lines = [
        service.format_reference(ref, idx)
        for idx, ref in enumerate(refs, start=1)
    ]
    await edit_or_resend_text(
        query, context, "\n".join(lines), parse_mode="HTML",
        reply_markup=get_tree_references_keyboard(topic_id, lang=lang),
    )


# ══════════════════════════════════════════════════════════════════
# Admin flow — main panel & management
# ══════════════════════════════════════════════════════════════════


def _is_admin():
    from src.services.auth_service import is_admin as _shared_is_admin
    return _shared_is_admin


async def tree_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin' — render the Content Tree admin main panel.

    The panel manages whichever module's tree is selected, tracked in
    ``user_data["tree_module_id"]``.
    """
    query = update.callback_query
    if not query or not query.from_user:
        return
    await query.answer()
    is_admin = _is_admin()
    if not await is_admin(query.from_user.id):
        await query.edit_message_text(text=t(Keys.ADMIN_ACCESS_DENIED, lang=_get_admin_lang(context)))
        return
    lang = _get_admin_lang(context)
    if await _ensure_tree_module(context) is None:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return
    _clear_tree_pending(context)
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_TITLE, lang=lang),
        parse_mode="Markdown",
        reply_markup=get_tree_admin_main_keyboard(lang=lang),
    )


async def _guard_admin(
    update: Update, context: ContextTypes.DEFAULT_TYPE
) -> bool:
    """Answer the query and authorize the admin, rendering the deny screen."""
    query = update.callback_query
    if not query or not query.from_user:
        return False
    is_admin = _is_admin()
    ok = await is_admin(query.from_user.id)
    if not ok:
        await query.edit_message_text(
            text=t(Keys.ADMIN_ACCESS_DENIED, lang=_get_admin_lang(context))
        )
    return ok


async def tree_admin_children_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.sec.nodes:<node_id>' — manage children of a node.

    A node id of 0 (or ``treeadmin.manage.nodes``) lists the root sections for
    the module.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    _clear_tree_delete_ctx(context)
    try:
        node_id = int(query.data.replace("treeadmin.sec.nodes:", "").split(":")[0])
    except ValueError:
        return

    module_id = _get_tree_module_id(context)
    if module_id is None:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
            parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
        )
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        if node_id == _ROOT_ID:
            children = await service.get_sections(module_id)
            parent_name = ""
            parent_id = None
            parent_type = None
            back_cb = "treeadmin"
        else:
            parent = await service.get_section(node_id)
            if not parent:
                await edit_or_resend_text(
                    query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                    parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
                )
                return
            children = await service.repo.get_children(node_id)
            parent_name = parent.title
            parent_id = node_id
            parent_type = parent.node_type
            back_cb = (
                f"treeadmin.sec.nodes:{parent.parent_id}"
                if parent.parent_id
                else "treeadmin.sec.nodes:0"
            )

    text = t(Keys.TREE_ADMIN_NODES_TITLE, lang=lang, parent_name=parent_name)
    await edit_or_resend_text(
        query, context, text, parse_mode="Markdown",
        reply_markup=get_tree_admin_nodes_keyboard(
            children, parent_id, parent_type, lang=lang, back_cb=back_cb,
        ),
    )


async def tree_admin_manage_nodes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.manage.nodes' — list root sections for management."""
    query = update.callback_query
    if not query or not query.from_user:
        return
    await query.answer()
    # Reuse the root nodes list by pretending the callback was for node 0.
    new_query = query
    new_query.data = "treeadmin.sec.nodes:0"
    await tree_admin_children_callback(update, context)


async def tree_admin_node_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.sec:<id>' / 'treeadmin.subsec:<id>' / 'treeadmin.topic:<id>'.

    Render a node's detail screen with its admin actions depending on type.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    _clear_tree_delete_ctx(context)

    if query.data.startswith("treeadmin.sec:"):
        node_type = "section"
        prefix, key = "treeadmin.sec:", Keys.TREE_ADMIN_SECTION_TITLE
    elif query.data.startswith("treeadmin.subsec:"):
        node_type = "subsection"
        prefix, key = "treeadmin.subsec:", Keys.TREE_ADMIN_SUBSECTION_TITLE
    elif query.data.startswith("treeadmin.topic:"):
        node_type = "topic"
        prefix, key = "treeadmin.topic:", Keys.TREE_ADMIN_TOPIC_TITLE
    else:
        return
    try:
        node_id = int(query.data.replace(prefix, "").split(":")[0])
    except ValueError:
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        node = await service.get_section(node_id)
        if not node:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return

        if node_type == "topic":
            state = "🟢 Published" if node.is_published and node.is_active else (
                "🛑 Disabled" if not node.is_active else "🟡 Draft"
            )
            text = t(key, lang=lang, title=node.title, status=state)
            pages = await service.get_pages(node_id, active_only=False)
            if pages:
                text += "\n\n" + t(Keys.TREE_ADMIN_TOPIC_HAS_PAGES, lang=lang, count=len(pages))
        else:
            count = len(node.children)
            text = t(
                key, lang=lang,
                name=node.title,
                active=_tr_bool(node.is_active, lang),
                order=node.display_order,
                count=count,
            )

    await edit_or_resend_text(
        query, context, text, parse_mode="Markdown",
        reply_markup=get_tree_admin_node_keyboard(
            node.id, node_type, node.parent_id, lang=lang,
        ),
    )


# ══════════════════════════════════════════════════════════════════
# Admin flow — create section / subsection / topic
# ══════════════════════════════════════════════════════════════════


async def tree_admin_add_sec_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.add.sec' — prompt for the root section name."""
    query = update.callback_query
    if not query or not query.from_user:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    context.user_data["tree_pending"] = TreePending.ADD_SECTION_NAME
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_PROMPT_SECTION_NAME, lang=lang),
        parse_mode="Markdown",
    )


async def tree_admin_add_sub_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.add.sub:<parent_id>' — add a subsection.

    A parent id of 0 asks the admin to pick a container first.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)

    try:
        parent_id = int(query.data.replace("treeadmin.add.sub:", "").split(":")[0])
    except ValueError:
        return

    module_id = _get_tree_module_id(context)
    if module_id is None:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
            parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
        )
        return

    if parent_id == _ROOT_ID:
        await _pick_container_parent(
            query, context, module_id, "sub",
            t(Keys.TREE_ADMIN_PROMPT_SUBSECTION_NAME, lang=lang),
        )
        return

    context.user_data["tree_target_id"] = parent_id
    context.user_data["tree_pending"] = TreePending.ADD_SUB_NAME
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_PROMPT_SUBSECTION_NAME, lang=lang),
        parse_mode="Markdown",
    )


async def tree_admin_add_topic_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.add.topic:<parent_id>' — add a topic.

    A parent id of 0 asks the admin to pick a container first.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)

    try:
        parent_id = int(query.data.replace("treeadmin.add.topic:", "").split(":")[0])
    except ValueError:
        return

    module_id = _get_tree_module_id(context)
    if module_id is None:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
            parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
        )
        return

    if parent_id == _ROOT_ID:
        await _pick_container_parent(
            query, context, module_id, "topic",
            t(Keys.TREE_ADMIN_PROMPT_TOPIC_PARENT, lang=lang),
        )
        return

    context.user_data["tree_target_id"] = parent_id
    context.user_data["tree_pending"] = TreePending.ADD_TOPIC_TITLE
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_PROMPT_TOPIC_TITLE, lang=lang),
        parse_mode="Markdown",
    )


async def _pick_container_parent(
    query, context: ContextTypes.DEFAULT_TYPE, module_id: int, kind: str, prompt: str
) -> None:
    """Render a parent picker for the strict Section → Subsection → Topic tree.

    Subsections are created inside sections; topics are created inside
    subsections, so the listed containers follow the node type being added.
    """
    lang = _get_admin_lang(context)
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        if kind == "topic":
            containers = await service.repo.get_subsections(module_id)
        else:
            containers = await service.get_sections(module_id)

    if not containers:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
            parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
        )
        return

    context.user_data["tree_pending"] = TreePending.ADD_TOPIC_PARENT
    keyboard = InlineKeyboardMarkup([
        [InlineKeyboardButton(c.title, callback_data=f"treeadmin.{kind}.pick:{c.id}")]
        for c in containers
    ] + [
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="treeadmin")]
    ])
    await edit_or_resend_text(query, context, prompt, parse_mode="Markdown", reply_markup=keyboard)


async def tree_admin_pick_parent_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.<kind>.pick:<container_id>' — pick the parent container."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)

    data = query.data
    if data.startswith("treeadmin.sub.pick:"):
        kind, prompt_key = "sub", Keys.TREE_ADMIN_PROMPT_SUBSECTION_NAME
    elif data.startswith("treeadmin.topic.pick:"):
        kind, prompt_key = "topic", Keys.TREE_ADMIN_PROMPT_TOPIC_TITLE
    else:
        return

    try:
        parent_id = int(data.split(":")[-1])
    except ValueError:
        return

    context.user_data["tree_target_id"] = parent_id
    context.user_data["tree_pending"] = (
        TreePending.ADD_SUB_NAME if kind == "sub" else TreePending.ADD_TOPIC_TITLE
    )
    await edit_or_resend_text(
        query, context, t(prompt_key, lang=lang), parse_mode="Markdown",
    )


async def tree_pending_message(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle free text entered while a tree admin action is pending."""
    pending = context.user_data.get("tree_pending")
    if pending in (None, TreePending.NONE):
        return

    if not update.message or not update.effective_user:
        return
    lang = _get_admin_lang(context)
    text = (update.message.text or "").strip()
    module_id = _get_tree_module_id(context)

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)

        if pending == TreePending.ADD_SECTION_NAME:
            if module_id is None:
                context.user_data.pop("tree_pending", None)
                await update.message.reply_text(
                    t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
                    reply_markup=get_tree_admin_main_keyboard(lang=lang),
                )
                return
            if text.lower().startswith(_CANCEL):
                context.user_data.pop("tree_pending", None)
                await update.message.reply_text(t(Keys.TREE_ADMIN_ABORTED, lang=lang))
                return
            if not text:
                await update.message.reply_text(t(Keys.TREE_ADMIN_ERR_EMPTY, lang=lang))
                context.user_data["tree_pending"] = TreePending.ADD_SECTION_NAME
                return
            section = await service.create_section(module_id, name=text)
            context.user_data.pop("tree_pending", None)
            await update.message.reply_text(
                t(Keys.TREE_ADMIN_SECTION_ADDED, lang=lang, name=section.title),
                reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return

        if pending == TreePending.ADD_SUB_NAME:
            parent_id = context.user_data.get("tree_target_id")
            if text.lower().startswith(_CANCEL):
                context.user_data.pop("tree_pending", None)
                await update.message.reply_text(t(Keys.TREE_ADMIN_ABORTED, lang=lang))
                return
            if not text:
                await update.message.reply_text(t(Keys.TREE_ADMIN_ERR_EMPTY, lang=lang))
                context.user_data["tree_pending"] = TreePending.ADD_SUB_NAME
                return
            if module_id is None or not parent_id:
                context.user_data.pop("tree_pending", None)
                await update.message.reply_text(
                    t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
                    reply_markup=get_tree_admin_main_keyboard(lang=lang),
                )
                return
            parent = await service.get_section(parent_id)
            if parent is None or parent.node_type != "section":
                context.user_data.pop("tree_pending", None)
                context.user_data.pop("tree_target_id", None)
                await update.message.reply_text(
                    t(Keys.TREE_ADMIN_ERR_BAD_PARENT, lang=lang),
                    reply_markup=get_tree_admin_main_keyboard(lang=lang),
                )
                return
            subsection = await service.create_subsection(
                module_id, parent_id, name=text
            )
            context.user_data.pop("tree_pending", None)
            context.user_data.pop("tree_target_id", None)
            await update.message.reply_text(
                t(Keys.TREE_ADMIN_SUBSECTION_ADDED, lang=lang, name=subsection.title),
                reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return

        if pending == TreePending.ADD_TOPIC_TITLE:
            parent_id = context.user_data.get("tree_target_id")
            if text.lower().startswith(_CANCEL):
                context.user_data.pop("tree_pending", None)
                await update.message.reply_text(t(Keys.TREE_ADMIN_ABORTED, lang=lang))
                return
            if not text:
                await update.message.reply_text(t(Keys.TREE_ADMIN_ERR_EMPTY, lang=lang))
                context.user_data["tree_pending"] = TreePending.ADD_TOPIC_TITLE
                return
            if module_id is None or not parent_id:
                context.user_data.pop("tree_pending", None)
                await update.message.reply_text(
                    t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
                    reply_markup=get_tree_admin_main_keyboard(lang=lang),
                )
                return
            parent = await service.get_section(parent_id)
            if parent is None or parent.node_type != "subsection":
                context.user_data.pop("tree_pending", None)
                context.user_data.pop("tree_target_id", None)
                await update.message.reply_text(
                    t(Keys.TREE_ADMIN_ERR_BAD_PARENT, lang=lang),
                    reply_markup=get_tree_admin_main_keyboard(lang=lang),
                )
                return
            topic = await service.create_topic(module_id, parent_id=parent_id, title=text)
            context.user_data["tree_draft_id"] = topic.id
            context.user_data["tree_pending"] = TreePending.ADD_TOPIC_RICH_TEXT
            await update.message.reply_text(
                t(Keys.TREE_ADMIN_TOPIC_ADDED, lang=lang, title=topic.title) + "\n\n" +
                t(Keys.TREE_ADMIN_PROMPT_RICH_TEXT, lang=lang),
            )
            return

        if pending == TreePending.ADD_TOPIC_RICH_TEXT:
            draft_id = context.user_data.get("tree_draft_id")
            context.user_data.pop("tree_pending", None)
            context.user_data.pop("tree_draft_id", None)
            if not text.lower().startswith(_CANCEL):
                rich = capture_content(update.message.text, text, update.message.entities)
                await service.create_page(draft_id, rich_text=rich)
                await service.publish_topic(draft_id)
            await update.message.reply_text(
                t(Keys.TREE_ADMIN_SAVED, lang=lang),
                reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return

        if pending == TreePending.EDIT_TITLE:
            target = context.user_data.get("tree_target_id")
            context.user_data.pop("tree_pending", None)
            context.user_data.pop("tree_target_id", None)
            if text.lower().startswith(_CANCEL) or not text:
                return
            await _update_node_title(service, target, text)
            await update.message.reply_text(
                t(Keys.TREE_ADMIN_SAVED, lang=lang),
                reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return

        if pending == TreePending.EDIT_RICH_TEXT:
            target = context.user_data.get("tree_target_id")
            context.user_data.pop("tree_pending", None)
            context.user_data.pop("tree_target_id", None)
            if text.lower().startswith(_CANCEL):
                rich = None
            else:
                rich = capture_content(update.message.text, text, update.message.entities)
            await service.update_topic(target, rich_text=rich)
            await update.message.reply_text(
                t(Keys.TREE_ADMIN_SAVED, lang=lang),
                reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return

        if pending == TreePending.ADD_PAGE_TEXT:
            topic_id = context.user_data.get("tree_target_id")
            context.user_data.pop("tree_pending", None)
            context.user_data.pop("tree_target_id", None)
            if text.lower().startswith(_CANCEL) or not text:
                await update.message.reply_text(
                    t(Keys.TREE_ADMIN_ABORTED, lang=lang),
                    reply_markup=get_tree_admin_main_keyboard(lang=lang),
                )
                return
            topic = await service.get_topic(topic_id) if topic_id else None
            had_content = bool(
                topic
                and (
                    topic.rich_text
                    or await service.get_pages(topic_id, active_only=False)
                )
            )
            rich = capture_content(update.message.text, text, update.message.entities)
            await service.create_page(topic_id, rich_text=rich)
            if topic and not had_content:
                await service.publish_topic(topic_id)
            await update.message.reply_text(
                t(Keys.TREE_ADMIN_PAGE_ADDED, lang=lang),
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton(
                            t(Keys.COMMON_BACK, lang=lang),
                            callback_data=f"treeadmin.pages:{topic_id}",
                        )
                    ]
                ]),
            )
            return

        if pending == TreePending.EDIT_PAGE_TEXT:
            page_id = context.user_data.get("tree_target_id")
            topic_id = context.user_data.get("tree_page_topic_id")
            context.user_data.pop("tree_pending", None)
            context.user_data.pop("tree_target_id", None)
            context.user_data.pop("tree_page_topic_id", None)
            if text.lower().startswith(_CANCEL):
                rich = None
            else:
                rich = capture_content(update.message.text, text, update.message.entities)
            await service.update_page(page_id, rich_text=rich)
            await update.message.reply_text(
                t(Keys.TREE_ADMIN_SAVED, lang=lang),
                reply_markup=InlineKeyboardMarkup([
                    [
                        InlineKeyboardButton(
                            t(Keys.COMMON_BACK, lang=lang),
                            callback_data=f"treeadmin.pages:{topic_id}",
                        )
                    ]
                ]),
            )
            return

        if pending in (
            TreePending.ADD_REF_TITLE,
            TreePending.ADD_REF_AUTHORS,
            TreePending.ADD_REF_JOURNAL,
            TreePending.ADD_REF_YEAR,
        ):
            await _consume_ref_field(update, context, service, pending, text, lang)
            return


async def _update_node_title(service: ContentTreeService, node_id: int, text: str) -> None:
    """Update a node's title, routing to the correct service method by type."""
    node = await service.get_section(node_id)
    if not node:
        return
    if node.node_type == "topic":
        await service.update_topic(node_id, title=text)
    else:
        await service.update_section(node_id, name=text)


# ══════════════════════════════════════════════════════════════════
# Admin flow — rename / toggle / publish / edit
# ══════════════════════════════════════════════════════════════════


async def tree_admin_rename_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.rename:<node_id>' — prompt for a new node name."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        node_id = int(query.data.replace("treeadmin.rename:", "").split(":")[0])
    except ValueError:
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        node = await service.get_section(node_id)
        if not node:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        if node.node_type == "topic":
            prompt_key = Keys.TREE_ADMIN_PROMPT_TOPIC_TITLE
        elif node.node_type == "subsection":
            prompt_key = Keys.TREE_ADMIN_PROMPT_SUBSECTION_NAME
        else:
            prompt_key = Keys.TREE_ADMIN_PROMPT_SECTION_NAME

    context.user_data["tree_target_id"] = node_id
    context.user_data["tree_pending"] = TreePending.EDIT_TITLE
    await edit_or_resend_text(
        query, context, t(prompt_key, lang=lang), parse_mode="Markdown",
    )


async def tree_admin_toggle_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.toggle:<node_id>' — toggle a node's active state."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        node_id = int(query.data.replace("treeadmin.toggle:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        node = await service.get_section(node_id)
        if not node:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        if node.node_type == "topic":
            await service.update_topic(node_id, is_active=not node.is_active)
        else:
            await service.update_section(node_id, is_active=not node.is_active)
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_SAVED, lang=lang),
        parse_mode="Markdown",
        reply_markup=get_tree_admin_main_keyboard(lang=lang),
    )


async def tree_admin_publish_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.publish:<node_id>' — toggle draft/published (topics)."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        node_id = int(query.data.replace("treeadmin.publish:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        node = await service.get_section(node_id)
        if not node:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        context.user_data["tree_module_id"] = node.module_id
        await service.update_topic(node_id, is_published=not node.is_published)
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_SAVED, lang=lang),
        parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
    )


async def tree_admin_edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.edit:<node_id>' — edit a topic's rich text.

    Editing routes through the shared global content pipeline
    (capture_content → encode/store → decode → render_stored_content):
    the current stored rich text is rendered via ``build_content_edit_prompt``
    and shown to the admin before they send a replacement.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        node_id = int(query.data.replace("treeadmin.edit:", "").split(":")[0])
    except ValueError:
        return
    context.user_data["tree_target_id"] = node_id
    context.user_data["tree_pending"] = TreePending.EDIT_RICH_TEXT

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        node = await service.get_section(node_id)
        if not node:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        first_page = None
        if node.node_type == "topic":
            pages = await service.get_pages(node_id, active_only=False)
            first_page = pages[0] if pages else None
        text = build_content_edit_prompt(
            title=node.title,
            stored=node.rich_text,
            lang=lang,
        )

    if first_page is not None:
        await _start_page_text_edit(query, context, first_page, lang)
        return
    await edit_or_resend_text(query, context, text, parse_mode="HTML")


# ══════════════════════════════════════════════════════════════════
# Admin flow — delete (generic nodes)
# ══════════════════════════════════════════════════════════════════


async def tree_admin_delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.del:<node_id>' — show a node-delete confirmation.

    It renders a confirmation screen and stores the bound deletion target; the
    actual deletion happens exclusively in ``tree_admin_delete_confirm``.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)

    if not await _guard_admin(update, context):
        return

    try:
        node_id = int(query.data.replace("treeadmin.del:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        node = await service.get_section(node_id)
        if not node:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        if node.node_type == "topic":
            count = 0
            title = node.title
        else:
            count = await service.count_children(node_id)
            title = node.title

    context.user_data["tree_del_ctx"] = ("node", node_id)
    if node.node_type == "topic":
        message = t(
            Keys.TREE_ADMIN_DELETE_TOPIC_CONFIRM, lang=lang, title=title
        )
    else:
        message = t(
            Keys.TREE_ADMIN_DELETE_CONFIRM, lang=lang, name=title, count=count
        )
    await edit_or_resend_text(
        query, context, message, parse_mode="Markdown",
        reply_markup=get_tree_admin_confirm_keyboard(
            confirm_action=f"treeadmin.del.confirm:{node_id}",
            node_id=node_id,
            lang=lang,
        ),
    )


async def tree_admin_delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.del.confirm:<node_id>' — delete the confirmed node.

    Only this explicit Confirm action performs the deletion. The callback data
    carries the node id and the bound ``tree_del_ctx`` must match, so a
    stale/forged confirmation can never delete a different object.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)

    if not await _guard_admin(update, context):
        return

    try:
        node_id = int(query.data.replace("treeadmin.del.confirm:", "").split(":")[0])
    except ValueError:
        return

    bound = context.user_data.get("tree_del_ctx")
    if bound != ("node", node_id):
        _clear_tree_delete_ctx(context)
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        node = await service.get_section(node_id)
        if not node:
            _clear_tree_delete_ctx(context)
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        await service.delete_section(node_id)
    _clear_tree_delete_ctx(context)
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_DELETED, lang=lang),
        parse_mode="Markdown",
        reply_markup=get_tree_admin_main_keyboard(lang=lang),
    )


# ══════════════════════════════════════════════════════════════════
# Admin flow — references management
# ══════════════════════════════════════════════════════════════════


async def tree_ref_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.ref.add:<node_id>' — prompt for the reference title."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        node_id = int(query.data.replace("treeadmin.ref.add:", "").split(":")[0])
    except ValueError:
        return
    context.user_data["tree_ref_topic_id"] = node_id
    context.user_data["tree_draft_ref"] = {}
    context.user_data["tree_pending"] = TreePending.ADD_REF_TITLE
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_PROMPT_REF_TITLE, lang=lang),
        parse_mode="Markdown",
    )


async def tree_refs_admin_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.refs:<node_id>' — list a node's references (admin)."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        node_id = int(query.data.replace("treeadmin.refs:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        refs = await service.get_references(node_id)
    if refs:
        rendered = "\n".join(
            service.format_reference(r, i) for i, r in enumerate(refs, start=1)
        )
        text = t(Keys.TREE_ADMIN_REF_LIST_TITLE, lang=lang, references=rendered)
        parse = "HTML"
    else:
        text = t(Keys.TREE_ADMIN_REF_LIST_TITLE, lang=lang, references="—")
        parse = "Markdown"
    await edit_or_resend_text(
        query, context, text, parse_mode=parse,
        reply_markup=get_tree_admin_refs_keyboard(refs, node_id, lang=lang),
    )


async def tree_ref_delete_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.ref.del:<ref_id>' — show a reference-delete confirmation.

    It renders a confirmation screen and stores the bound deletion target; the
    actual deletion happens exclusively in ``tree_ref_delete_confirm``.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)

    if not await _guard_admin(update, context):
        return

    try:
        ref_id = int(query.data.replace("treeadmin.ref.del:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        ref = await service.get_reference(ref_id)
        if not ref:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        title = ref.title
        node_id = ref.content_node_id
    context.user_data["tree_del_ctx"] = ("reference", ref_id)
    await edit_or_resend_text(
        query, context,
        t(Keys.TREE_ADMIN_DELETE_REF_CONFIRM, lang=lang, title=title),
        parse_mode="Markdown",
        reply_markup=get_tree_admin_confirm_keyboard(
            confirm_action=f"treeadmin.ref.del.confirm:{ref_id}",
            node_id=node_id,
            lang=lang,
        ),
    )


async def tree_ref_delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.ref.del.confirm:<ref_id>' — delete the confirmed ref.

    Only this explicit Confirm action performs the deletion, and only for an
    admin whose bound ``tree_del_ctx`` matches the reference id carried in the
    callback data.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)

    if not await _guard_admin(update, context):
        return

    try:
        ref_id = int(query.data.replace("treeadmin.ref.del.confirm:", "").split(":")[0])
    except ValueError:
        return

    bound = context.user_data.get("tree_del_ctx")
    if bound != ("reference", ref_id):
        _clear_tree_delete_ctx(context)
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        ref = await service.get_reference(ref_id)
        if not ref:
            _clear_tree_delete_ctx(context)
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        await service.delete_reference(ref_id)
    _clear_tree_delete_ctx(context)
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_DELETED, lang=lang),
        parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
    )


async def _consume_ref_field(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    service: ContentTreeService,
    pending: TreePending,
    text: str,
    lang: str,
) -> None:
    """Consume one reference-input field and progress the add-reference flow."""
    draft = context.user_data.setdefault("tree_draft_ref", {})
    node_id = context.user_data.get("tree_ref_topic_id")
    is_cancel = text.lower().startswith(_CANCEL)

    if pending == TreePending.ADD_REF_TITLE:
        if is_cancel:
            context.user_data.pop("tree_pending", None)
            context.user_data.pop("tree_draft_ref", None)
            await update.message.reply_text(t(Keys.TREE_ADMIN_ABORTED, lang=lang))
            return
        draft["title"] = text
        context.user_data["tree_pending"] = TreePending.ADD_REF_AUTHORS
        await update.message.reply_text(
            t(Keys.TREE_ADMIN_PROMPT_REF_AUTHORS, lang=lang),
            parse_mode="Markdown",
        )
        return

    if pending == TreePending.ADD_REF_AUTHORS:
        draft["authors"] = None if is_cancel else text
        context.user_data["tree_pending"] = TreePending.ADD_REF_JOURNAL
        await update.message.reply_text(
            t(Keys.TREE_ADMIN_PROMPT_REF_JOURNAL, lang=lang),
            parse_mode="Markdown",
        )
        return

    if pending == TreePending.ADD_REF_JOURNAL:
        draft["journal"] = None if is_cancel else text
        context.user_data["tree_pending"] = TreePending.ADD_REF_YEAR
        await update.message.reply_text(
            t(Keys.TREE_ADMIN_PROMPT_REF_YEAR, lang=lang),
            parse_mode="Markdown",
        )
        return

    if pending == TreePending.ADD_REF_YEAR:
        if is_cancel:
            draft["year"] = None
        else:
            try:
                draft["year"] = int(text)
            except ValueError:
                await update.message.reply_text(
                    t(Keys.TREE_ADMIN_ERR_YEAR, lang=lang),
                    parse_mode="Markdown",
                )
                return

        await service.add_reference(
            content_node_id=node_id,
            title=draft.get("title", ""),
            authors=draft.get("authors"),
            journal=draft.get("journal"),
            year=draft.get("year"),
        )
        context.user_data.pop("tree_pending", None)
        context.user_data.pop("tree_draft_ref", None)
        context.user_data.pop("tree_ref_topic_id", None)
        await update.message.reply_text(
            t(Keys.TREE_ADMIN_REF_ADDED, lang=lang),
            reply_markup=get_tree_admin_main_keyboard(lang=lang),
        )


# ══════════════════════════════════════════════════════════════════
# Admin flow — Topic pages (internal division of a Topic)
# ══════════════════════════════════════════════════════════════════


def _page_label(page, index: int, lang: str) -> str:
    """Return the display label of a page, 1-based, e.g. ``[Page 1]``.

    Numbering is user-facing and starts at 1 even though pages are stored in
    0-based ``display_order`` internally.
    """
    return t(Keys.TREE_USER_PAGE_LABEL, lang=lang, n=index + 1)


async def tree_admin_pages_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.pages:<topic_id>' — manage a topic's pages.

    A topic with existing text but no pages yet is offered a seed choice:
    reuse the current text as [Page 1] or start with a new page.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    _clear_tree_delete_ctx(context)
    try:
        topic_id = int(query.data.replace("treeadmin.pages:", "").split(":")[0])
    except ValueError:
        return
    await _render_admin_pages(query, context, topic_id, lang)


async def _render_admin_pages(query, context, topic_id: int, lang: str) -> None:
    """Render the admin pages-management screen for a topic."""
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        topic = await service.get_topic(topic_id)
        if not topic or topic.node_type != "topic":
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        pages = await service.get_pages(topic_id, active_only=False)

    if not pages and topic.rich_text:
        await edit_or_resend_text(
            query, context, t(Keys.TREE_ADMIN_PAGE_PROMPT_SEED, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_tree_admin_page_seed_keyboard(topic_id, lang=lang),
        )
        return

    if not pages:
        rendered = "—"
    else:
        rendered = "\n".join(
            f"{_page_label(p, i, lang)} {'✅' if p.is_active else '⛔'}"
            for i, p in enumerate(pages)
        )
    text = t(
        Keys.TREE_ADMIN_PAGES_TITLE, lang=lang, title=topic.title, pages=rendered
    )
    await edit_or_resend_text(
        query, context, text, parse_mode="Markdown",
        reply_markup=get_tree_admin_pages_keyboard(pages, topic_id, lang=lang),
    )


async def tree_admin_page_seed_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.page.seed:<topic_id>' — reuse topic text as [Page 1]."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        topic_id = int(query.data.replace("treeadmin.page.seed:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        topic = await service.get_topic(topic_id)
        if not topic or topic.node_type != "topic":
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        if topic.rich_text:
            await service.create_page(topic_id, rich_text=topic.rich_text)
    await _render_admin_pages(query, context, topic_id, lang)


async def tree_admin_page_nav_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.page:<page_id>' — render a single page's admin actions."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    _clear_tree_delete_ctx(context)
    try:
        page_id = int(query.data.replace("treeadmin.page:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        page = await service.get_page(page_id)
        if not page:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        topic_id = page.content_node_id
        pages = await service.get_pages(topic_id, active_only=False)
        index = next((i for i, p in enumerate(pages) if p.id == page_id), 0)

    text = t(Keys.TREE_ADMIN_PAGE_EDIT_TITLE, lang=lang, n=index)
    await edit_or_resend_text(
        query, context, text, parse_mode="Markdown",
        reply_markup=get_tree_admin_page_keyboard(page_id, topic_id, lang=lang),
    )


async def tree_admin_page_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.page.add:<topic_id>' — prompt for the new page's text."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        topic_id = int(query.data.replace("treeadmin.page.add:", "").split(":")[0])
    except ValueError:
        return
    context.user_data["tree_target_id"] = topic_id
    context.user_data["tree_pending"] = TreePending.ADD_PAGE_TEXT
    await edit_or_resend_text(
        query, context, t(Keys.TREE_ADMIN_PROMPT_PAGE_TEXT, lang=lang),
        parse_mode="Markdown",
    )


async def _start_page_text_edit(query, context, page, lang: str) -> None:
    """Enter the ``EDIT_PAGE_TEXT`` flow for a single page.

    Shared by the per-page editor entry (``treeadmin.page.edit``) and by the
    topic-edit entry when the topic already has pages, so topic content is
    always edited as pages instead of the legacy ``rich_text`` column.
    """
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        topic_id = page.content_node_id
        pages = await service.get_pages(topic_id, active_only=False)
        index = next((i for i, p in enumerate(pages) if p.id == page.id), 0)
        title = _page_label(page, index, lang)
        stored = page.rich_text

    context.user_data["tree_target_id"] = page.id
    context.user_data["tree_page_topic_id"] = topic_id
    context.user_data["tree_pending"] = TreePending.EDIT_PAGE_TEXT
    text = build_content_edit_prompt(title=title, stored=stored, lang=lang)
    await edit_or_resend_text(query, context, text, parse_mode="HTML")


async def tree_admin_page_edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.page.edit:<page_id>' — edit a page's rich text."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        page_id = int(query.data.replace("treeadmin.page.edit:", "").split(":")[0])
    except ValueError:
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        page = await service.get_page(page_id)
        if not page:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return

    await _start_page_text_edit(query, context, page, lang)


async def tree_admin_page_toggle(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.page.toggle:<page_id>' — toggle a page's active state."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        page_id = int(query.data.replace("treeadmin.page.toggle:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        page = await service.get_page(page_id)
        if not page:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        topic_id = page.content_node_id
        await service.update_page(page_id, is_active=not page.is_active)
    await _render_admin_pages(query, context, topic_id, lang)


async def tree_admin_page_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.page.del:<page_id>' — show a page-delete confirmation."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)
    try:
        page_id = int(query.data.replace("treeadmin.page.del:", "").split(":")[0])
    except ValueError:
        return
    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        page = await service.get_page(page_id)
        if not page:
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        pages = await service.get_pages(page.content_node_id, active_only=False)
        index = next((i for i, p in enumerate(pages) if p.id == page_id), 0)
        label = _page_label(page, index, lang)

    context.user_data["tree_del_ctx"] = ("page", page_id)
    await edit_or_resend_text(
        query, context,
        t(Keys.TREE_ADMIN_PAGE_DELETE_CONFIRM, lang=lang, label=label),
        parse_mode="Markdown",
        reply_markup=get_tree_admin_confirm_keyboard(
            confirm_action=f"treeadmin.page.del.confirm:{page_id}",
            node_id=page_id,
            lang=lang,
        ),
    )


async def tree_admin_page_delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'treeadmin.page.del.confirm:<page_id>' — delete the confirmed page.

    Only this explicit Confirm action performs the deletion, and only when the
    bound ``tree_del_ctx`` matches the page id carried in the callback data.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    lang = _get_admin_lang(context)

    if not await _guard_admin(update, context):
        return

    try:
        page_id = int(query.data.replace("treeadmin.page.del.confirm:", "").split(":")[0])
    except ValueError:
        return

    bound = context.user_data.get("tree_del_ctx")
    if bound != ("page", page_id):
        _clear_tree_delete_ctx(context)
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        page = await service.get_page(page_id)
        if not page:
            _clear_tree_delete_ctx(context)
            await edit_or_resend_text(
                query, context, t(Keys.ERROR_NOT_FOUND, lang=lang),
                parse_mode="Markdown", reply_markup=get_tree_admin_main_keyboard(lang=lang),
            )
            return
        topic_id = page.content_node_id
        await service.delete_page(page_id)
    _clear_tree_delete_ctx(context)
    await _render_admin_pages(query, context, topic_id, lang)


# ══════════════════════════════════════════════════════════════════
# Cycle protection
# ══════════════════════════════════════════════════════════════════


async def _guard_cycle(
    service: ContentTreeService, node_id: int, new_parent_id: int | None
) -> bool:
    """Return True when moving *node_id* under *new_parent_id* is safe.

    Refuses to reparent a node under itself or one of its own descendants
    (``repo.is_descendant``), which would break the tree adjacency invariant.
    """
    if new_parent_id is None or new_parent_id == node_id:
        return False
    if await service.repo.is_descendant(new_parent_id, node_id):
        return False
    return True
