"""Temporary admin-only Legacy Topics migration area.

Lists topics that are not yet inside the new Section → Subsection → Topic →
Content hierarchy and lets an admin move a topic under a chosen subsection
(Section first, then Subsection). A move only updates the topic's
``parent_id`` — title, rich text, media, references, flags and ordering are
preserved exactly as they are. No topic is ever touched unless the admin
explicitly moves it.

This is a self-contained migration utility, deliberately separate from the
normal content-management flow. Once every legacy topic has been migrated it
can be removed without affecting the tree system by deleting:

* this module,
* the ``legacy_*`` imports and handler registrations in ``main.py``,
* the ``LEGACY_*`` keys in ``src.i18n.keys`` and the ``legacy.*`` strings in
  ``src/i18n/locales/*.json``,
* the "Legacy Topics" button in ``get_tree_admin_main_keyboard``.
"""

from __future__ import annotations

import logging

from sqlalchemy import select
from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes

import src.core.database.engine as database_engine
from src.handlers.content_tree import _ensure_tree_module
from src.i18n import Keys, t
from src.keyboards.main_menu import get_main_menu_keyboard
from src.models.content_node import ContentNode
from src.services.content_tree_service import ContentTreeService
from src.utils.messaging import edit_or_resend_text

logger = logging.getLogger(__name__)


def _admin_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    """Admin panels default to Arabic; matches the rest of the admin area."""
    return context.user_data.get("language_code", "ar")


async def _guard_admin(update: Update, context: ContextTypes.DEFAULT_TYPE) -> bool:
    """Answer the query and authorize the admin, rendering the deny screen."""
    from src.services.auth_service import is_admin

    query = update.callback_query
    if not query or not query.from_user:
        return False
    ok = await is_admin(query.from_user.id)
    if not ok:
        await query.edit_message_text(
            text=t(Keys.ADMIN_ACCESS_DENIED, lang=_admin_lang(context))
        )
    return ok


async def _legacy_topics(module_id: int) -> list[ContentNode]:
    """Return the module's topics that are not yet under a subsection."""
    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(ContentNode)
            .where(ContentNode.module_id == module_id, ContentNode.node_type == "topic")
            .order_by(ContentNode.display_order, ContentNode.title)
        )
        topics: list[ContentNode] = list(result.scalars().all())
        sub_ids = set(
            (
                await session.execute(
                    select(ContentNode.id).where(
                        ContentNode.module_id == module_id,
                        ContentNode.node_type == "subsection",
                    )
                )
            ).scalars().all()
        )
        return [topic for topic in topics if topic.parent_id not in sub_ids]


async def _is_legacy(session, topic: ContentNode) -> bool:
    """A topic is legacy until it sits directly under a subsection.

    The parent is resolved with an explicit query (the async engine does not
    support lazy loading of relationships in this codebase).
    """
    from src.repositories.content_node_repository import ContentNodeRepository

    if topic.parent_id is None:
        return True
    parent = await ContentNodeRepository(session).get_node(topic.parent_id)
    return parent is None or parent.node_type != "subsection"


async def _render_legacy_list(
    query,
    context: ContextTypes.DEFAULT_TYPE,
    module_id: int,
    *,
    notice: str | None = None,
) -> None:
    """Edit the current message to show the live list of legacy topics."""
    lang = _admin_lang(context)
    topics = await _legacy_topics(module_id)

    parts: list[str] = []
    if notice:
        parts.append(notice)
    if topics:
        parts.append(t(Keys.LEGACY_TITLE, lang=lang))
    else:
        parts.append(t(Keys.LEGACY_EMPTY, lang=lang))
    text = "\n".join(parts)

    keyboard: list[list[InlineKeyboardButton]] = [
        [
            InlineKeyboardButton(
                f"{t(Keys.LEGACY_BTN_MOVE, lang=lang)} · "
                f"{'\u2705' if topic.is_published else '\u26d4'} {topic.title}",
                callback_data=f"legacy.move:{topic.id}",
            )
        ]
        for topic in topics
    ]
    keyboard.append(
        [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="treeadmin")]
    )
    await edit_or_resend_text(
        query,
        context,
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def legacy_admin_open(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'legacy.open' — render the Legacy Topics migration list."""
    query = update.callback_query
    if not query or not query.from_user:
        return
    await query.answer()
    if not await _guard_admin(update, context):
        return
    lang = _admin_lang(context)
    module_id = await _ensure_tree_module(context)
    if module_id is None:
        await edit_or_resend_text(
            query,
            context,
            t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return
    await _render_legacy_list(query, context, module_id)


async def legacy_move_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'legacy.move:<topic_id>' — pick the target Section."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    if not await _guard_admin(update, context):
        return
    lang = _admin_lang(context)
    module_id = await _ensure_tree_module(context)
    if module_id is None:
        await edit_or_resend_text(
            query,
            context,
            t(Keys.TREE_ADMIN_ERR_NOT_FOUND, lang=lang),
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return

    try:
        topic_id = int(query.data.replace("legacy.move:", ""))
    except (TypeError, ValueError):
        await _render_legacy_list(query, context, module_id)
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        topic = await service.get_topic(topic_id)
        if topic is None or not await _is_legacy(session, topic):
            notice = t(Keys.LEGACY_ALREADY_MOVED, lang=lang)
            await _render_legacy_list(query, context, module_id, notice=notice)
            return
        sections = await service.get_sections(module_id)
        title = topic.title

    keyboard = [
        [
            InlineKeyboardButton(
                section.title,
                callback_data=f"legacy.sec.pick:{topic_id}:{section.id}",
            )
        ]
        for section in sections
    ]
    keyboard.append(
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang), callback_data="legacy.open"
            )
        ]
    )
    text = t(Keys.LEGACY_PROMPT_SECTION, lang=lang).format(title=title)
    await edit_or_resend_text(
        query,
        context,
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def legacy_sec_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'legacy.sec.pick:<topic_id>:<section_id>' — pick the Subsection."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    if not await _guard_admin(update, context):
        return
    lang = _admin_lang(context)
    module_id = await _ensure_tree_module(context)
    if module_id is None:
        return

    try:
        raw = query.data.replace("legacy.sec.pick:", "")
        topic_id, section_id = (int(part) for part in raw.split(":"))
    except (TypeError, ValueError):
        await _render_legacy_list(query, context, module_id)
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        topic = await service.get_topic(topic_id)
        section = await service.get_section(section_id)
        if topic is None or section is None or not await _is_legacy(session, topic):
            notice = t(Keys.LEGACY_ALREADY_MOVED, lang=lang)
            await _render_legacy_list(query, context, module_id, notice=notice)
            return
        children = await service.repo.get_children(section_id)
        subsections = [child for child in children if child.node_type == "subsection"]
        topic_title = topic.title
        section_title = section.title

    if not subsections:
        text = t(Keys.LEGACY_NO_SUBSECTION, lang=lang)
        keyboard = [
            [
                InlineKeyboardButton(
                    t(Keys.COMMON_BACK, lang=lang),
                    callback_data=f"legacy.move:{topic_id}",
                )
            ]
        ]
    else:
        text = t(Keys.LEGACY_PROMPT_SUBSECTION, lang=lang).format(
            title=topic_title, section=section_title
        )
        keyboard = [
            [
                InlineKeyboardButton(
                    subsection.title,
                    callback_data=(
                        f"legacy.sub.pick:{topic_id}:{section_id}:{subsection.id}"
                    ),
                )
            ]
            for subsection in subsections
        ]
        keyboard.append(
            [
                InlineKeyboardButton(
                    t(Keys.COMMON_BACK, lang=lang),
                    callback_data=f"legacy.move:{topic_id}",
                )
            ]
        )
    await edit_or_resend_text(
        query,
        context,
        text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(keyboard),
    )


async def legacy_sub_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'legacy.sub.pick:<topic_id>:<section_id>:<subsection_id>' — move.

    Reparents the topic under the chosen subsection. Content, media and
    references are untouched; the topic then appears under the subsection in
    both the admin panel and the user-facing hierarchy.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return
    await query.answer()
    if not await _guard_admin(update, context):
        return
    lang = _admin_lang(context)
    module_id = await _ensure_tree_module(context)
    if module_id is None:
        return

    try:
        raw = query.data.replace("legacy.sub.pick:", "")
        topic_id, section_id, subsection_id = (int(part) for part in raw.split(":"))
    except (TypeError, ValueError):
        await _render_legacy_list(query, context, module_id)
        return

    async with database_engine.async_session_factory() as session:
        service = ContentTreeService(session)
        topic = await service.get_topic(topic_id)
        subsection = await service.repo.get_node(subsection_id)
        if topic is None or subsection is None or subsection.node_type != "subsection":
            notice = t(Keys.LEGACY_ALREADY_MOVED, lang=lang)
            await _render_legacy_list(query, context, module_id, notice=notice)
            return
        if not await _is_legacy(session, topic):
            notice = t(Keys.LEGACY_ALREADY_MOVED, lang=lang)
            await _render_legacy_list(query, context, module_id, notice=notice)
            return
        section = await service.get_section(section_id)
        topic_title = topic.title
        section_title = section.title if section else ""
        subsection_title = subsection.title
        moved = await service.update_topic(topic_id, parent_id=subsection_id)

    if moved:
        notice = t(Keys.LEGACY_MOVED, lang=lang).format(
            title=topic_title,
            section=section_title,
            subsection=subsection_title,
        )
    else:
        notice = t(Keys.LEGACY_ALREADY_MOVED, lang=lang)
    await _render_legacy_list(query, context, module_id, notice=notice)
