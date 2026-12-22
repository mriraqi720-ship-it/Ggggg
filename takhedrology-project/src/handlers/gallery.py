"""Centralized Gallery subsystem for the Admin Panel and user-facing viewer.

The Gallery lets an admin manage a topic's images through a single
Section → Topic → Images flow, covering BOTH the standard ``topics``-based
modules (Drugs, etc.) and the database-driven Content Tree (Airway). The
Section picker is derived from the project's actual content stores, so only
modules that truly have content (topics or calculator configs or tree nodes)
are listed.

Two backends are used, reusing the project's single ``media`` table:
  * standard module topics → ``topic_media`` junction (placement="gallery")
  * content-tree topics    → ``content_node_media`` junction (cover disabled)

Cover support is per-module (``GALLERY_COVER_POLICY``): Drugs/Calculators
allow multiple covers, the content-tree (Airway) disallows covers, everything
else defaults to a single cover.

The user-facing carousel is delivered as a native Telegram media group
(horizontal swipe + position dots, no navigation arrows).
"""

from __future__ import annotations

import logging

from sqlalchemy import delete, select, update
from sqlalchemy.orm import selectinload

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import ContextTypes, ConversationHandler

import src.core.database.engine as database_engine
from src.config.module_sections import get_gallery_cover_policy
from src.i18n import Keys, t
from src.repositories.content_node_repository import ContentNodeRepository
from src.repositories.media_repository import MediaRepository
from src.services.admin_service import AdminService
from src.services.media_service import MediaService, resolve_image_input
from src.states.admin import AdminState

logger = logging.getLogger(__name__)

# user_data keys
_GAL_MODE = "gal_mode"            # "gallery_add" | "gallery_manage"
_GAL_UPLOAD = "gal_upload"        # {kind, topic_id, mode} pending upload
_GAL_REORDER_A = "gal_reorder_a"  # media_id of the first reorder selection


def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("language_code", "ar")


def _back_button(lang: str, callback_data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data=callback_data)


# ── Section (module + Airway) picker ──────────────────────────────────


async def _guard_admin(update: Update) -> bool:
    """Return True if the callback user is an admin.

    Defense-in-depth: gallery callbacks are registered inside the admin
    conversation, but we still enforce the shared authorization so a direct
    callback invocation can never reach gallery mutation handlers.
    """
    query = update.callback_query
    if not query or not query.from_user:
        return False
    from src.services.auth_service import is_admin

    return await is_admin(query.from_user.id)


async def admin_gallery_add_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gallery.add' — Section → Topic → upload flow."""
    if not await _guard_admin(update):
        return ConversationHandler.END
    return await _render_gallery_sections(update, context, "gallery_add")


async def admin_gallery_manage_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gallery.manage' — Section → Topic → manage flow."""
    if not await _guard_admin(update):
        return ConversationHandler.END
    return await _render_gallery_sections(update, context, "gallery_manage")


async def _render_gallery_sections(update: Update, context: ContextTypes.DEFAULT_TYPE, mode: str) -> int:
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    context.user_data[_GAL_MODE] = mode

    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        modules = await service.get_content_modules()
        tree_repo = ContentNodeRepository(session)
        airway_module = next((m for m in modules if m.slug == "airway"), None)
        airway_sections = (
            await tree_repo.get_roots(airway_module.id, active_only=False)
            if airway_module
            else []
        )

    # The `airway` module is the Content Tree container, not a topics module:
    # in the bot it is only ever browsed as Airway → sections → topics → images.
    # Represent it as a single hierarchy entry below (its sections) instead of
    # as a generic module, so "Airway Management" and its tree sections are not
    # duplicated as two independent top-level rows.
    modules = [m for m in modules if m.slug != "airway"]

    rows: list[list[InlineKeyboardButton]] = []
    for m in modules:
        rows.append([
            InlineKeyboardButton(m.display_name, callback_data=f"admin.gal.mod:{m.id}:{mode}")
        ])
    if airway_sections:
        label = (airway_module.display_name if airway_module else "") or t(
            Keys.ADMIN_GALLERY_AIRWAY, lang=lang
        )
        rows.append([
            InlineKeyboardButton(label, callback_data=f"admin.gal.airway:{mode}")
        ])
    rows.append([_back_button(lang, "admin.back")])

    title = t(Keys.ADMIN_GALLERY_ADD_IMAGE, lang=lang) if mode == "gallery_add" else t(
        Keys.ADMIN_GALLERY_TITLE, lang=lang
    )
    await query.edit_message_text(text=title, parse_mode="Markdown", reply_markup=InlineKeyboardMarkup(rows))
    return AdminState.MAIN_MENU


async def _gal_module_topics(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.mod:MOD_ID:MODE' — list module topics."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.mod:", "").split(":")
    module_id, mode = int(parts[0]), parts[1]
    async with database_engine.async_session_factory() as session:
        service = AdminService(session)
        module = await service.get_module_by_id(module_id)
        topics = await service.get_topics_for_module(module_id)
    context.user_data["gal_section"] = ("mod", module_id)

    rows = [
        [InlineKeyboardButton(tp.title, callback_data=f"admin.gal.topic:{tp.id}:{mode}")]
        for tp in topics
    ]
    if not rows:
        await _gal_no_topics(update, context, module.display_name if module else "")
        return AdminState.MAIN_MENU
    rows.append([_back_button(lang, f"admin.gal.back:sec:{mode}")])
    title = (module.display_name if module else "") or t(Keys.ADMIN_GALLERY_TITLE, lang=lang)
    await query.edit_message_text(
        text=f"**{title}**\n\n{t(Keys.ADMIN_GALLERY_PROMPT_TOPIC, lang=lang)}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


async def _render_tree_container(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    query,
    lang: str,
    container_id: int,
    mode: str,
) -> None:
    """Render a content-tree container's children for gallery navigation.

    Follows the tree semantics: containers (section/subsection) drill deeper
    into the hierarchy, and only topic leaves open the gallery manage screen.
    Back returns to the previous gallery level (the container's own parent),
    so arbitrarily nested containers are handled without hardcoding names.
    """
    async with database_engine.async_session_factory() as session:
        repo = ContentNodeRepository(session)
        container = await repo.get_node(container_id)
        children = await repo.get_children(container_id)

    rows: list[list[InlineKeyboardButton]] = []
    for child in children:
        if child.node_type == "topic":
            rows.append([
                InlineKeyboardButton(
                    child.title, callback_data=f"admin.gal.airtopic:{child.id}:{mode}"
                )
            ])
        else:
            rows.append([
                InlineKeyboardButton(
                    child.title, callback_data=f"admin.gal.airsec:{child.id}:{mode}"
                )
            ])

    title = f"[{t(Keys.ADMIN_GALLERY_AIRWAY, lang=lang)}] " + (container.title if container else "")
    if not rows:
        await _gal_no_topics(
            update, context, title,
            back_cb=f"admin.gal.back:airsec:{container_id}:{mode}",
        )
        return
    rows.append([_back_button(lang, f"admin.gal.back:airsec:{container_id}:{mode}")])
    await query.edit_message_text(
        text=f"**{title}**\n\n{t(Keys.ADMIN_GALLERY_PROMPT_TOPIC, lang=lang)}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def _gal_airway_topics(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.airsec:CONTAINER_ID:MODE' — list content-tree children.

    Containers (section/subsection) drill deeper; only topic leaves open the
    gallery manage screen (see ``_render_tree_container``).
    """
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.airsec:", "").split(":")
    container_id, mode = int(parts[0]), parts[1]
    context.user_data["gal_section"] = ("airway", container_id)
    await _render_tree_container(update, context, query, lang, container_id, mode)
    return AdminState.MAIN_MENU


async def _resolve_airway_module_id() -> int | None:
    """Return the id of the curated airway (content tree) module, if seeded."""
    from src.models.module import Module

    async with database_engine.async_session_factory() as session:
        result = await session.execute(select(Module.id).where(Module.slug == "airway"))
        return result.scalar_one_or_none()


async def _render_airway_sections_screen(query, lang: str, mode: str) -> None:
    """Render the content-tree root sections under the Airway Management entry."""
    module_id = await _resolve_airway_module_id()
    async with database_engine.async_session_factory() as session:
        repo = ContentNodeRepository(session)
        sections = await repo.get_roots(module_id, active_only=False) if module_id else []

    rows = [
        [InlineKeyboardButton(s.title, callback_data=f"admin.gal.airsec:{s.id}:{mode}")]
        for s in sections
    ]
    rows.append([_back_button(lang, f"admin.gal.back:sec:{mode}")])
    title = t(Keys.ADMIN_GALLERY_AIRWAY, lang=lang)
    if not sections:
        await query.edit_message_text(
            text=f"**{title}**\n\n{t(Keys.ADMIN_GALLERY_EMPTY_TOPIC, lang=lang)}",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup([[_back_button(lang, f"admin.gal.back:sec:{mode}")]]),
        )
        return
    await query.edit_message_text(
        text=f"**{title}**\n\n{t(Keys.ADMIN_GALLERY_PROMPT_TOPIC, lang=lang)}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )


async def _gal_airway_sections(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.airway:MODE' — show Airway CMS sections under Airway."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    mode = query.data.replace("admin.gal.airway:", "")
    await _render_airway_sections_screen(query, lang, mode)
    context.user_data["gal_section"] = ("airway", None)
    return AdminState.MAIN_MENU


async def _gal_no_topics(
    update: Update,
    context: ContextTypes.DEFAULT_TYPE,
    title: str,
    *,
    back_cb: str | None = None,
) -> None:
    lang = _get_user_lang(context)
    mode = context.user_data.get(_GAL_MODE, "gallery_manage")
    text = title or t(Keys.ADMIN_GALLERY_TITLE, lang=lang)
    await update.callback_query.edit_message_text(
        text=f"**{text}**\n\n{t(Keys.ADMIN_GALLERY_EMPTY_TOPIC, lang=lang)}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [_back_button(lang, back_cb or f"admin.gal.back:sec:{mode}")]
        ]),
    )


# ── Data loading ───────────────────────────────────────────────────────


async def _gal_topic_title(kind: str, topic_id: int) -> str:
    if kind == "airway":
        from src.models.content_node import ContentNode
        async with database_engine.async_session_factory() as session:
            topic = await session.get(ContentNode, topic_id)
            return topic.title if topic else ""
    from src.models.topic import Topic
    async with database_engine.async_session_factory() as session:
        topic = await session.get(Topic, topic_id)
        return topic.title if topic else ""


async def _load_gallery(kind: str, topic_id: int) -> list[dict]:
    """Return gallery image items for a topic (with is_cover flag)."""
    if kind == "airway":
        async with database_engine.async_session_factory() as session:
            from src.models.content_node_media import content_node_media

            repo = ContentNodeRepository(session)
            media_list = await repo.get_media_for_topic(topic_id)
            result = await session.execute(
                select(content_node_media.c.media_id).where(
                    content_node_media.c.content_node_id == topic_id,
                    content_node_media.c.is_cover.is_(True),
                )
            )
            cover_ids = {row[0] for row in result.all()}
            return [
                {"media": m, "placement": "gallery", "display_order": i, "is_cover": m.id in cover_ids}
                for i, m in enumerate(media_list)
            ]
    async with database_engine.async_session_factory() as session:
        repo = MediaRepository(session)
        svc = MediaService(repo)
        links = await svc.get_topic_media(topic_id)
        return [l for l in links if l["placement"] == "gallery" and l["media"].is_image]


async def _resolve_cover_policy(kind: str, topic_id: int) -> tuple[bool, bool]:
    """Return (cover_enabled, cover_multi) for a topic."""
    if kind == "airway":
        return False, False
    from src.models.topic import Topic
    async with database_engine.async_session_factory() as session:
        result = await session.execute(
            select(Topic).where(Topic.id == topic_id).options(selectinload(Topic.module))
        )
        topic = result.scalar_one_or_none()
        slug = topic.module.slug if (topic and topic.module) else ""
    policy = get_gallery_cover_policy(slug)
    if policy == "none":
        return False, False
    if policy == "multi":
        return True, True
    return True, False


def _media_label(media) -> str:
    return media.title or media.file_name or str(media.id)


async def _build_manage_rows(kind: str, topic_id: int, mode: str, lang: str):
    """Build the manage-screen keyboard rows for a topic."""
    gallery = await _load_gallery(kind, topic_id)
    rows: list[list[InlineKeyboardButton]] = []
    for idx, item in enumerate(gallery, start=1):
        media = item["media"]
        label = _media_label(media)
        if item.get("is_cover"):
            label = f"[{t(Keys.ADMIN_GALLERY_COVER, lang=lang)}] {label}"
        rows.append([
            InlineKeyboardButton(f"{idx}. {label}", callback_data=f"admin.gal.img:{kind}:{topic_id}:{media.id}:{mode}")
        ])
    if not rows:
        rows.append([InlineKeyboardButton(t(Keys.ADMIN_GALLERY_NO_MEDIA, lang=lang), callback_data="admin.gal.noop")])
    actions = [InlineKeyboardButton(
        t(Keys.ADMIN_GALLERY_ADD_PHOTO, lang=lang),
        callback_data=f"admin.gal.add:{kind}:{topic_id}:{mode}",
    )]
    if len(gallery) > 1:
        actions.append(InlineKeyboardButton(
            t(Keys.ADMIN_GALLERY_REORDER, lang=lang),
            callback_data=f"admin.gal.reo:{kind}:{topic_id}:{mode}",
        ))
    rows.append(actions)
    rows.append([_back_button(lang, f"admin.gal.back:list:{kind}:{topic_id}:{mode}")])
    return rows, gallery


# ── Topic manage screen ────────────────────────────────────────────────


async def _gal_topic_manage(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.topic:TOPIC_ID:MODE' / 'admin.gal.airtopic:TOPIC_ID:MODE'."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    if query.data.startswith("admin.gal.airtopic:"):
        kind = "airway"
        prefix = "admin.gal.airtopic:"
    else:
        kind = "topic"
        prefix = "admin.gal.topic:"
    parts = query.data.replace(prefix, "").split(":")
    topic_id, mode = int(parts[0]), parts[1]

    if kind == "airway":
        async with database_engine.async_session_factory() as session:
            node = await ContentNodeRepository(session).get_node(topic_id)
        if node and node.node_type != "topic":
            # A container node reached via a topic callback is never a gallery
            # page: descend into it instead of offering Add Images on it.
            await _render_tree_container(update, context, query, lang, topic_id, mode)
            return AdminState.MAIN_MENU

    title = await _gal_topic_title(kind, topic_id)
    rows, _gallery = await _build_manage_rows(kind, topic_id, mode, lang)
    await query.edit_message_text(
        text=t(Keys.ADMIN_GALLERY_MANAGE_TITLE, lang=lang, title=title),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


# ── Image detail / actions ─────────────────────────────────────────────


async def _gal_image_detail(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.img:KIND:TOPIC:MEDIA:MODE'."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.img:", "").split(":")
    kind, topic_id, media_id, mode = parts[0], int(parts[1]), int(parts[2]), parts[3]
    cover_enabled, cover_multi = await _resolve_cover_policy(kind, topic_id)

    media = await _get_media(media_id)
    label = _media_label(media) if media else str(media_id)

    rows: list[list[InlineKeyboardButton]] = []
    rows.append([InlineKeyboardButton(
        t(Keys.ADMIN_GALLERY_PREVIEW, lang=lang),
        callback_data=f"admin.gal.preview:{kind}:{topic_id}:{media_id}",
    )])
    if cover_enabled:
        rows.append([InlineKeyboardButton(
            t(Keys.ADMIN_GALLERY_SET_COVER, lang=lang),
            callback_data=f"admin.gal.setcover:{kind}:{topic_id}:{media_id}",
        )])
    rows.append([InlineKeyboardButton(
        t(Keys.ADMIN_GALLERY_DELETE, lang=lang),
        callback_data=f"admin.gal.del:{kind}:{topic_id}:{media_id}:{mode}",
    )])
    rows.append([_back_button(lang, f"admin.gal.back:manage:{kind}:{topic_id}:{mode}")])

    await query.edit_message_text(
        text=f"**{label}**\n\n{t(Keys.ADMIN_GALLERY_MANAGE_TITLE, lang=lang, title=label)}",
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


async def _get_media(media_id: int):
    async with database_engine.async_session_factory() as session:
        repo = MediaRepository(session)
        return await repo.get_media_by_id(media_id)


async def _gal_preview(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.preview:KIND:TOPIC:MEDIA' — send image to chat."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.preview:", "").split(":")
    media_id = int(parts[2])
    media = await _get_media(media_id)
    if not media:
        await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
        return AdminState.MAIN_MENU
    try:
        kind_input, value = resolve_image_input(media)
        if kind_input == "file_id":
            await context.bot.send_photo(
                chat_id=query.message.chat_id, photo=value, caption=_media_label(media),
            )
        elif kind_input == "path":
            with open(value, "rb") as f:
                await context.bot.send_photo(
                    chat_id=query.message.chat_id, photo=f, caption=_media_label(media),
                )
        else:
            await query.answer(text=t(Keys.ERROR_NOT_FOUND, lang=lang), show_alert=True)
    except Exception:
        logger.exception("Error previewing media %d", media_id)
        await query.answer(text=t(Keys.ERROR_GENERAL, lang=lang), show_alert=True)
    return AdminState.MAIN_MENU


async def _gal_set_cover(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.setcover:KIND:TOPIC:MEDIA'."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.setcover:", "").split(":")
    kind, topic_id, media_id = parts[0], int(parts[1]), int(parts[2])
    async with database_engine.async_session_factory() as session:
        repo = MediaRepository(session)
        svc = MediaService(repo)
        await svc.set_cover_image(topic_id, media_id)
        await session.commit()
    await query.edit_message_text(
        text=t(Keys.ADMIN_GALLERY_COVER_SET, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [_back_button(lang, f"admin.gal.back:list:{kind}:{topic_id}:gallery_manage")]
        ]),
    )
    return AdminState.MAIN_MENU


# ── Add image (photo upload) ───────────────────────────────────────────


async def _gal_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.add:KIND:TOPIC:MODE' — prompt for a photo."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.add:", "").split(":")
    kind, topic_id, mode = parts[0], int(parts[1]), parts[2]
    context.user_data[_GAL_UPLOAD] = {"kind": kind, "topic_id": topic_id, "mode": mode}
    await query.edit_message_text(
        text=t(Keys.ADMIN_GALLERY_PROMPT_UPLOAD, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([[_back_button(lang, "admin.back")]]),
    )
    return AdminState.GALLERY_UPLOAD


async def gallery_photo_receive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle a photo upload — download, store and link to the topic gallery."""
    if not update.message or not update.effective_user or not update.message.photo:
        return AdminState.GALLERY_UPLOAD

    lang = _get_user_lang(context)
    pending = context.user_data.get(_GAL_UPLOAD)
    if not pending:
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END

    kind = pending["kind"]
    topic_id = pending["topic_id"]
    mode = pending.get("mode", "gallery_manage")

    from src.config import settings
    photo = update.message.photo[-1]
    file_id = photo.file_id
    original_filename = f"photo_{getattr(photo, 'file_unique_id', '') or 'gallery'}.jpg"
    mime_type = "image/jpeg"

    max_bytes = settings.media_max_size_mb * 1024 * 1024
    size = getattr(photo, "file_size", None)
    if size and size > max_bytes:
        await update.message.reply_text(text=t(
            Keys.EDITOR_MEDIA_TOO_LARGE, lang=lang,
            size=f"{size / (1024 * 1024):.1f} MB", max_size=settings.media_max_size_mb,
        ))
        return AdminState.GALLERY_UPLOAD

    user_id = update.effective_user.id
    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.admin_repository import AdminRepository
            repo = MediaRepository(session)
            media_svc = MediaService(repo)
            admin_user = await AdminRepository(session).get_user_by_telegram_id(user_id)
            uploaded_by = admin_user.id if admin_user else None

            media_id = await media_svc.download_from_telegram(
                context.bot, file_id,
                original_filename=original_filename,
                mime_type=mime_type,
                uploaded_by=uploaded_by,
            )
            if kind == "airway":
                tree_repo = ContentNodeRepository(session)
                count = len(await tree_repo.get_media_for_topic(topic_id))
                await tree_repo.link_media(topic_id, media_id, display_order=count)
            else:
                await media_svc.attach_to_topic(topic_id, media_id, placement="gallery")
            await session.commit()
    except Exception:
        logger.exception("Error saving gallery image for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ADMIN_GALLERY_UPLOAD_FAILED, lang=lang))
        return AdminState.GALLERY_UPLOAD

    context.user_data.pop(_GAL_UPLOAD, None)
    await update.message.reply_text(text=t(Keys.ADMIN_GALLERY_IMAGE_ADDED, lang=lang))
    title = await _gal_topic_title(kind, topic_id)
    rows, _gallery = await _build_manage_rows(kind, topic_id, mode, lang)
    await update.message.reply_text(
        text=t(Keys.ADMIN_GALLERY_MANAGE_TITLE, lang=lang, title=title),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


# ── Reorder (two-tap swap) ─────────────────────────────────────────────


async def _gal_reorder_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.reo:KIND:TOPIC:MODE' — begin reorder."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.reo:", "").split(":")
    kind, topic_id, mode = parts[0], int(parts[1]), parts[2]
    context.user_data[_GAL_REORDER_A] = None
    context.user_data["gal_reorder_ctx"] = (kind, topic_id, mode)
    gallery = await _load_gallery(kind, topic_id)
    rows = [
        [InlineKeyboardButton(
            f"{i}. {_media_label(item['media'])}",
            callback_data=f"admin.gal.reo.pick:{kind}:{topic_id}:{item['media'].id}:{mode}",
        )]
        for i, item in enumerate(gallery, start=1)
    ]
    rows.append([_back_button(lang, f"admin.gal.back:manage:{kind}:{topic_id}:{mode}")])
    await query.edit_message_text(
        text=t(Keys.ADMIN_GALLERY_REORDER_TITLE, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return AdminState.MAIN_MENU


async def _gal_reorder_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.reo.pick:KIND:TOPIC:MEDIA:MODE'."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.reo.pick:", "").split(":")
    kind, topic_id, media_id = parts[0], int(parts[1]), int(parts[2])
    mode = parts[3]
    ctx = context.user_data.get("gal_reorder_ctx") or (kind, topic_id, mode)
    _kind, _topic_id, _mode = ctx
    topic_id = int(_topic_id)
    mode = _mode
    a_id = context.user_data.get(_GAL_REORDER_A)

    if a_id is None:
        context.user_data[_GAL_REORDER_A] = media_id
        gallery = await _load_gallery(kind, topic_id)
        labels = {item["media"].id: _media_label(item["media"]) for item in gallery}
        a_label = labels.get(media_id, str(media_id))
        rows = [
            [InlineKeyboardButton(
                f"{i}. {_media_label(item['media'])}",
                callback_data=f"admin.gal.reo.pick:{kind}:{topic_id}:{item['media'].id}:{mode}",
            )]
            for i, item in enumerate(gallery, start=1)
        ]
        rows.append([_back_button(lang, f"admin.gal.back:manage:{kind}:{topic_id}:{mode}")])
        await query.edit_message_text(
            text=t(Keys.ADMIN_GALLERY_REORDER_PROMPT_A, lang=lang, a=a_label),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return AdminState.MAIN_MENU

    if a_id == media_id:
        await query.answer(text=t(Keys.ADMIN_GALLERY_REORDER_SELECTED, lang=lang), show_alert=True)
        return AdminState.MAIN_MENU

    await _swap_gallery(kind, topic_id, a_id, media_id)
    context.user_data.pop(_GAL_REORDER_A, None)
    context.user_data.pop("gal_reorder_ctx", None)
    await query.edit_message_text(
        text=t(Keys.ADMIN_GALLERY_REORDER_SWAPPED, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [_back_button(lang, f"admin.gal.back:manage:{kind}:{topic_id}:{mode}")]
        ]),
    )
    return AdminState.MAIN_MENU


async def _swap_gallery(kind: str, topic_id: int, media_id_a: int, media_id_b: int) -> None:
    async with database_engine.async_session_factory() as session:
        if kind == "airway":
            from src.models.content_node_media import content_node_media

            result = await session.execute(
                select(content_node_media.c.media_id, content_node_media.c.display_order)
                .where(content_node_media.c.content_node_id == topic_id)
                .order_by(content_node_media.c.display_order)
            )
            rows = {row[0]: row[1] for row in result.all()}
            if media_id_a not in rows or media_id_b not in rows:
                return
            order_a, order_b = rows[media_id_a], rows[media_id_b]
            await session.execute(
                update(content_node_media)
                .where(
                    content_node_media.c.content_node_id == topic_id,
                    content_node_media.c.media_id == media_id_a,
                )
                .values(display_order=order_b)
            )
            await session.execute(
                update(content_node_media)
                .where(
                    content_node_media.c.content_node_id == topic_id,
                    content_node_media.c.media_id == media_id_b,
                )
                .values(display_order=order_a)
            )
            await session.commit()
            return
        repo = MediaRepository(session)
        svc = MediaService(repo)
        await svc.swap(topic_id, media_id_a, media_id_b)
        await session.commit()


# ── Delete (with confirm) ──────────────────────────────────────────────


async def _gal_delete_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.del:KIND:TOPIC:MEDIA:MODE' — ask confirmation."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.del:", "").split(":")
    kind, topic_id, media_id, mode = parts[0], int(parts[1]), int(parts[2]), parts[3]
    context.user_data["gal_del_ctx"] = (kind, topic_id, media_id, mode)
    await query.edit_message_text(
        text=t(Keys.ADMIN_GALLERY_DELETE_CONFIRM, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(
                t(Keys.ADMIN_GALLERY_DELETE, lang=lang),
                callback_data=f"admin.gal.del.yes:{kind}:{topic_id}:{media_id}:{mode}",
            )],
            [_back_button(lang, f"admin.gal.back:manage:{kind}:{topic_id}:{mode}")],
        ]),
    )
    return AdminState.MAIN_MENU


async def _gal_delete_yes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.del.yes:KIND:TOPIC:MEDIA:MODE' — confirm delete."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    parts = query.data.replace("admin.gal.del.yes:", "").split(":")
    kind, topic_id, media_id, mode = parts[0], int(parts[1]), int(parts[2]), parts[3]
    async with database_engine.async_session_factory() as session:
        if kind == "airway":
            repo = ContentNodeRepository(session)
            await repo.unlink_media(topic_id, int(media_id))
        else:
            repo = MediaRepository(session)
            svc = MediaService(repo)
            await svc.remove_from_topic(topic_id, int(media_id))
        await session.commit()
    await query.edit_message_text(
        text=t(Keys.ADMIN_GALLERY_DELETE_OK, lang=lang),
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [_back_button(lang, f"admin.gal.back:list:{kind}:{topic_id}:{mode}")]
        ]),
    )
    return AdminState.MAIN_MENU


# ── Back navigation ────────────────────────────────────────────────────


async def _gal_back_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'admin.gal.back:...' — return to the parent gallery screen."""
    query = update.callback_query
    if not query or not query.data or not query.from_user:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    data = query.data.replace("admin.gal.back:", "")
    dest, *rest = data.split(":")
    mode = context.user_data.get(_GAL_MODE, "gallery_manage")

    if dest == "sec":
        return await _render_gallery_sections(update, context, mode)

    if dest == "airway":
        lang = _get_user_lang(context)
        await _render_airway_sections_screen(query, lang, mode)
        return AdminState.MAIN_MENU

    if dest == "airsec":
        # Back from a container listing — show the previous gallery level
        # (the container's own parent, or the root sections overview).
        container_id = int(rest[0])
        async with database_engine.async_session_factory() as session:
            repo = ContentNodeRepository(session)
            container = await repo.get_node(container_id)
        if container and container.parent_id is not None:
            await _render_tree_container(update, context, query, lang, container.parent_id, mode)
        else:
            await _render_airway_sections_screen(query, lang, mode)
        return AdminState.MAIN_MENU

    if dest == "list":
        kind, ref, _mode = rest
        ref = int(ref)
        if kind == "airway":
            # Back from a topic gallery — return to its containing container's
            # listing (the correct previous gallery level).
            async with database_engine.async_session_factory() as session:
                repo = ContentNodeRepository(session)
                node = await repo.get_node(ref)
            if node and node.parent_id is not None:
                await _render_tree_container(update, context, query, lang, node.parent_id, mode)
            else:
                await _render_airway_sections_screen(query, lang, mode)
            return AdminState.MAIN_MENU

        async with database_engine.async_session_factory() as session:
            service = AdminService(session)
            module = await service.get_module_by_id(ref)
            topics = await service.get_topics_for_module(ref)
        rows = [
            [InlineKeyboardButton(tp.title, callback_data=f"admin.gal.topic:{tp.id}:{mode}")]
            for tp in topics
        ]
        title = module.display_name if module else ""
        rows.append([_back_button(lang, f"admin.gal.back:sec:{mode}")])
        await query.edit_message_text(
            text=f"**{title}**\n\n{t(Keys.ADMIN_GALLERY_PROMPT_TOPIC, lang=lang)}",
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return AdminState.MAIN_MENU

    if dest == "manage":
        kind, topic_id, _mode = rest
        context.user_data.pop(_GAL_REORDER_A, None)
        context.user_data.pop("gal_reorder_ctx", None)
        context.user_data.pop("gal_del_ctx", None)
        title = await _gal_topic_title(kind, int(topic_id))
        rows, _gallery = await _build_manage_rows(kind, int(topic_id), mode, lang)
        await query.edit_message_text(
            text=t(Keys.ADMIN_GALLERY_MANAGE_TITLE, lang=lang, title=title),
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(rows),
        )
        return AdminState.MAIN_MENU

    return AdminState.MAIN_MENU


async def admin_gallery_noop(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    if update.callback_query:
        await update.callback_query.answer()
    return AdminState.MAIN_MENU
