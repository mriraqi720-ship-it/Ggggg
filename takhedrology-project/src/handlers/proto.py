"""Prototype medical-card drug viewer (drugs module, Propofol only).

Experimental read-only UI on top of the existing Topic data. Reuses the same
repositories and section registry as the standard viewer but renders an
Arabic-first card layout with a populated-sections-only navigation grid.

Flows:
    proto.view:<topic_id>              → medical-card overview
    proto.sec:<topic_id>:<section_key> → full section content
    viewer.refs:<topic_id> / viewer.mcq:<topic_id> → existing refs / quiz flows

Section images:
    A single assigned image is sent as a photo with the section keyboard.
    Multiple assigned images are sent as a native Telegram album
    (MediaGroup) so the client renders its built-in media indicator;
    no synthetic pagination buttons are generated.
"""

from __future__ import annotations

import html
import logging
import urllib.parse
from pathlib import Path
from typing import TYPE_CHECKING, TypeGuard

from sqlalchemy import select
from sqlalchemy.orm import selectinload
from telegram import InlineKeyboardMarkup, InputMediaPhoto, Message

import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.services.auth_service import is_admin
from src.keyboards.proto import (
    get_proto_overview_keyboard,
    get_proto_section_keyboard,
    get_proto_section_title,
)
from src.models.topic import Topic
from src.models.topic_section import TopicSection
from src.repositories.drug_detail_repository import DrugDetailRepository
from src.repositories.mcq_repository import MCQRepository
from src.repositories.media_repository import MediaRepository
from src.services.media_service import resolve_image_input
from src.repositories.reference_repository import ReferenceRepository
from src.utils.content import render_stored_content
from src.utils.text_formatter import TextFormatter

if TYPE_CHECKING:
    from telegram import CallbackQuery, Update
    from telegram.ext import ContextTypes

    from src.models.drug_detail import DrugDetail

logger = logging.getLogger(__name__)

_MAX_MESSAGE_LENGTH = 4096
_MAX_PHOTO_CAPTION = 1024


def _esc(text: str) -> str:
    """HTML-escape user-derived content."""
    return html.escape(text, quote=True)


def _is_meaningful_content(value: str | None) -> TypeGuard[str]:
    """Whether a section stores real content (not empty or a placeholder)."""
    if not value:
        return False
    stripped = value.strip()
    if not stripped:
        return False
    return stripped != "."


def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    user_data = context.user_data
    if user_data is None:
        return "en"
    return str(user_data.get("language_code", "en"))


def _split_caption(text: str) -> tuple[str, str | None]:
    """Split a message into (caption, rest) at the photo-caption limit."""
    if len(text) <= _MAX_PHOTO_CAPTION:
        return text, None
    return text[:_MAX_PHOTO_CAPTION], text[_MAX_PHOTO_CAPTION:]


def _build_share_url(topic: Topic) -> str:
    """Build a share link for the drug card (name only, no description)."""
    text = topic.title
    return "https://t.me/share/url?text=" + urllib.parse.quote(text)


def _build_overview_text(
    topic: Topic,
    sections_data: dict[str, str],
    drug_detail: DrugDetail | None,
    lang: str,
) -> str:
    """Build the medical-card overview message (Arabic-first, HTML, emoji-free).

    Shows the basic identity (name / generic / classification) plus the Drug
    Information content inline as part of the main view. The short Description
    is not displayed. Every detailed section is opened through the navigation
    keyboard below.
    """
    parts: list[str] = []

    header = f"<b>{_esc(topic.title)}</b>"
    if drug_detail and drug_detail.generic_name:
        header += f" — <i>{_esc(drug_detail.generic_name)}</i>"
    parts.append(header)

    meta: list[str] = []
    if drug_detail and drug_detail.drug_class:
        meta.append(t(Keys.PROTO_CLASS, lang=lang, value=_esc(drug_detail.drug_class)))
    if drug_detail and drug_detail.trade_names_display and drug_detail.trade_names_display != "—":
        meta.append(t(Keys.PROTO_TRADE, lang=lang, value=_esc(drug_detail.trade_names_display)))
    if meta:
        parts.append("\n".join(meta))

    intro = sections_data.get("general_info")
    if _is_meaningful_content(intro):
        parts.append(t(Keys.PROTO_INTRO_TITLE, lang=lang))
        parts.append(render_stored_content(intro))

    text = "\n\n".join(parts)
    if len(text) > _MAX_MESSAGE_LENGTH:
        text = text[:_MAX_MESSAGE_LENGTH - 20] + "\n\n..."
    return text


async def _render_text(
    query: CallbackQuery,
    context: ContextTypes.DEFAULT_TYPE,
    text: str,
    keyboard: InlineKeyboardMarkup,
    lang: str,
) -> None:
    """Edit the current message, falling back to delete + fresh send on failure.

    The overview may have been delivered as a photo (cover image); Telegram
    rejects editMessageText for media messages, so we fall back to sending a
    fresh text message and remove the tapped (photo) message afterwards.
    """
    message = query.message
    if message is None:
        return
    try:
        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        return
    except Exception:
        logger.warning("Edit failed for prototype view (photo overview?), resending as new message")
    try:
        await context.bot.send_message(
            chat_id=message.chat.id,
            text=text,
            parse_mode="HTML",
            reply_markup=keyboard,
        )
        if isinstance(message, Message):
            try:
                await message.delete()
            except Exception:
                logger.warning("Failed to delete source message for prototype view")
    except Exception:
        logger.exception("Failed to send fallback message for prototype view")


async def _render_error(
    query: CallbackQuery,
    context: ContextTypes.DEFAULT_TYPE,
    lang: str,
) -> None:
    """Show a generic error, editing in place or falling back to a fresh send."""
    message = query.message
    if message is None:
        return
    try:
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
    except Exception:
        try:
            await context.bot.send_message(
                chat_id=message.chat.id,
                text=t(Keys.ERROR_GENERAL, lang=lang),
            )
        except Exception:
            logger.exception("Failed to render prototype error message")


# ── Overview ───────────────────────────────────────────────────────


async def build_reading_view_data(
    topic_id: int, lang: str, is_admin: bool = False,
) -> tuple[str, InlineKeyboardMarkup] | None:
    """Build the reading view (text + keyboard) for a drug topic.

    Returns ``(text, keyboard)`` or ``None`` if the topic is not found.
    This is a pure data helper with no side effects — safe to call from
    the editor handler to return the admin to the reading view.
    """
    from sqlalchemy import select as _sel
    from sqlalchemy.orm import selectinload as _seload

    try:
        async with database_engine.async_session_factory() as session:
            result = await session.execute(
                _sel(Topic)
                .where(Topic.id == topic_id)
                .options(_seload(Topic.module))
            )
            topic = result.scalar_one_or_none()
            if not topic or not topic.module:
                return None

            sec_result = await session.execute(
                _sel(TopicSection)
                .where(TopicSection.topic_id == topic_id)
                .order_by(TopicSection.id)
            )
            all_sections = sec_result.scalars().all()

            media_repo = MediaRepository(session)
            media_links = await media_repo.get_media_for_topic_with_links(topic_id)
            ref_repo = ReferenceRepository(session)
            references = await ref_repo.get_for_topic(topic_id)
            mcq_repo = MCQRepository(session)
            mcq_count = await mcq_repo.count_for_topic(topic_id)
            drug_repo = DrugDetailRepository(session)
            drug_detail = await drug_repo.get_by_topic_id(topic_id)

        populated = {
            s.section_key: s.section_data.strip()
            for s in all_sections
            if _is_meaningful_content(s.section_data)
        }

        text = _build_overview_text(topic, populated, drug_detail, lang)
        keyboard = get_proto_overview_keyboard(
            topic_id=topic_id,
            module_slug=topic.module.slug,
            populated_sections=list(populated.keys()),
            ref_count=len(references),
            mcq_count=mcq_count,
            lang=lang,
            is_admin=is_admin,
        )
        return text, keyboard

    except Exception:
        logger.exception("Error building reading view data for topic %d", topic_id)
        return None


async def show_proto_overview(
    query: CallbackQuery,
    context: ContextTypes.DEFAULT_TYPE,
    topic: Topic,
    lang: str,
) -> None:
    """Render the medical-card overview for a qualifying topic."""
    module_slug = topic.module.slug
    media_repo: MediaRepository | None = None

    try:
        async with database_engine.async_session_factory() as session:
            result = await session.execute(
                select(TopicSection)
                .where(TopicSection.topic_id == topic.id)
                .order_by(TopicSection.id)
            )
            sections = result.scalars().all()

            media_repo = MediaRepository(session)
            media_links = await media_repo.get_media_for_topic_with_links(topic.id)

            ref_repo = ReferenceRepository(session)
            references = await ref_repo.get_for_topic(topic.id)

            mcq_repo = MCQRepository(session)
            mcq_count = await mcq_repo.count_for_topic(topic.id)

            drug_detail = None
            if module_slug == "drugs":
                drug_repo = DrugDetailRepository(session)
                drug_detail = await drug_repo.get_by_topic_id(topic.id)

        sections_data: dict[str, str] = {}
        for s in sections:
            if _is_meaningful_content(s.section_data):
                sections_data[s.section_key] = s.section_data.strip()

        cover_media = None
        for item in media_links:
            if item["is_cover"]:
                cover_media = item["media"]
                break

        text = _build_overview_text(topic, sections_data, drug_detail, lang)
        can_edit = query.from_user is not None and await is_admin(query.from_user.id)
        keyboard = get_proto_overview_keyboard(
            topic_id=topic.id,
            module_slug=module_slug,
            populated_sections=list(sections_data.keys()),
            ref_count=len(references),
            mcq_count=mcq_count,
            share_url=_build_share_url(topic),
            lang=lang,
            is_admin=can_edit,
        )

        if cover_media:
            kind, value = resolve_image_input(cover_media)
            if kind != "none":
                try:
                    message = query.message
                    if message is None:
                        await _render_error(query, context, lang)
                        return
                    if isinstance(message, Message):
                        await message.delete()
                    caption, rest = _split_caption(text)
                    if kind == "file_id":
                        await context.bot.send_photo(
                            chat_id=message.chat.id,
                            photo=value,
                            caption=caption,
                            parse_mode="HTML",
                            reply_markup=keyboard if rest is None else None,
                        )
                    else:
                        with Path(value).open("rb") as photo_file:
                            await context.bot.send_photo(
                                chat_id=message.chat.id,
                                photo=photo_file,
                                caption=caption,
                                parse_mode="HTML",
                                reply_markup=keyboard if rest is None else None,
                            )
                    if rest is not None:
                        await context.bot.send_message(
                            chat_id=message.chat.id,
                            text=rest,
                            parse_mode="HTML",
                            reply_markup=keyboard,
                        )
                    return
                except Exception:
                    logger.warning("Failed to send prototype cover photo, falling back to text")

        await _render_text(query, context, text, keyboard, lang)

    except Exception:
        logger.exception("Error rendering prototype overview for topic %d", topic.id)
        await _render_error(query, context, lang)


async def proto_overview_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'proto.view:<topic_id>' — show medical-card overview."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)

    try:
        topic_id = int(query.data.replace("proto.view:", ""))
    except ValueError:
        await _render_error(query, context, lang)
        return

    try:
        async with database_engine.async_session_factory() as session:
            result = await session.execute(
                select(Topic)
                .where(Topic.id == topic_id)
                .options(selectinload(Topic.module))
            )
            topic = result.scalar_one_or_none()

        if not topic:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return

        await show_proto_overview(query, context, topic, lang)

    except Exception:
        logger.exception("Error opening prototype overview for topic %d", topic_id)
        await _render_error(query, context, lang)


# ── Section content ────────────────────────────────────────────────

async def proto_section_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'proto.sec:<topic_id>:<section_key>' — show full section content."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("proto.sec:", "").split(":")
    if len(parts) != 2:
        await _render_error(query, context, lang)
        return

    try:
        topic_id = int(parts[0])
    except ValueError:
        await _render_error(query, context, lang)
        return
    section_key = parts[1]

    try:
        async with database_engine.async_session_factory() as session:
            result = await session.execute(
                select(Topic)
                .where(Topic.id == topic_id)
                .options(selectinload(Topic.module))
            )
            topic = result.scalar_one_or_none()

            sec_result = await session.execute(
                select(TopicSection)
                .where(
                    TopicSection.topic_id == topic_id,
                    TopicSection.section_key == section_key,
                )
            )
            section = sec_result.scalar_one_or_none()

            # Load section images
            section_images: list = []
            if section:
                from src.repositories.section_media_repository import SectionMediaRepository
                sm_repo = SectionMediaRepository(session)
                section_images = await sm_repo.get_images(section.id)

        if not topic or not section or not _is_meaningful_content(section.section_data):
            # If section has no text but has images, still show them
            if section and section_images:
                await _render_section_with_images(
                    query, context, topic_id, section_key, section_images, lang,
                )
                return
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return

        section_title = _esc(get_proto_section_title(section_key, lang))
        # Render stored section content (plain or JSON-encoded) via the global
        # content system; the result already contains proper HTML formatting.
        content = render_stored_content(section.section_data)

        text = (
            f"<b>{section_title}</b>\n"
            f"{content}"
        )
        if len(text) > _MAX_MESSAGE_LENGTH:
            text = text[:_MAX_MESSAGE_LENGTH - 20] + "\n\n..."

        can_edit = query.from_user is not None and await is_admin(query.from_user.id)

        # If section has images, show them above the content; text-only otherwise
        if section_images:
            await _render_section_with_images(
                query, context, topic_id, section_key, section_images, lang,
                text=text,
            )
            return

        await _render_text(
            query,
            context,
            text,
            get_proto_section_keyboard(
                topic_id, lang=lang, is_admin=can_edit, section_key=section_key,
            ),
            lang,
        )

    except Exception:
        logger.exception("Error rendering prototype section %s for topic %d", section_key, topic_id)
        await _render_error(query, context, lang)


# ── Section media rendering ────────────────────────────────────────

_MAX_ALBUM_ITEMS = 10  # Telegram MediaGroup hard limit


async def _render_section_with_images(
    query: CallbackQuery,
    context: ContextTypes.DEFAULT_TYPE,
    topic_id: int,
    section_key: str,
    images: list,
    lang: str,
    text: str | None = None,
) -> None:
    """Render a section view with its assigned images.

    Single image → photo message; the section text is the caption and the
    section keyboard is attached directly.

    Multiple images → native Telegram album (MediaGroup), letting the client
    render its built-in media indicator. No synthetic pagination buttons are
    generated. The section keyboard travels on a follow-up control message
    below the album, together with any text that did not fit the caption.

    The text is independent from the images and never repeats per image.
    """
    message = query.message
    if message is None:
        return

    can_edit = query.from_user is not None and await is_admin(query.from_user.id)
    section_keyboard = get_proto_section_keyboard(
        topic_id, lang=lang, is_admin=can_edit, section_key=section_key,
    )

    available: list = []
    for img in images:
        kind, _value = resolve_image_input(img)
        if kind != "none":
            available.append(img)
    if not available:
        # No usable files — fall back to plain text rendering.
        if text:
            await _render_text(query, context, text, section_keyboard, lang)
        else:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
        return

    try:
        if isinstance(message, Message):
            await message.delete()

        caption: str | None = None
        rest: str | None = None
        if text:
            caption, rest = _split_caption(text)

        if len(available) == 1:
            kind, value = resolve_image_input(available[0])
            if kind == "file_id":
                await context.bot.send_photo(
                    chat_id=message.chat.id,
                    photo=value,
                    caption=caption,
                    parse_mode="HTML" if caption else None,
                    reply_markup=section_keyboard,
                )
            else:
                with Path(value).open("rb") as photo_file:
                    await context.bot.send_photo(
                        chat_id=message.chat.id,
                        photo=photo_file,
                        caption=caption,
                        parse_mode="HTML" if caption else None,
                        reply_markup=section_keyboard,
                    )
            if rest:
                await context.bot.send_message(
                    chat_id=message.chat.id,
                    text=rest,
                    parse_mode="HTML",
                )
            return

        album = available[:_MAX_ALBUM_ITEMS]
        if len(available) > _MAX_ALBUM_ITEMS:
            logger.warning(
                "Section %s of topic %d has %d images; sending first %d",
                section_key, topic_id, len(available), _MAX_ALBUM_ITEMS,
            )

        def _album_media(item) -> object:
            kind, value = resolve_image_input(item)
            if kind == "file_id":
                return value
            return Path(value).read_bytes()

        media_group = [
            InputMediaPhoto(
                media=_album_media(item),
                caption=caption if i == 0 else None,
                parse_mode="HTML" if (i == 0 and caption) else None,
            )
            for i, item in enumerate(album)
        ]
        await context.bot.send_media_group(chat_id=message.chat.id, media=media_group)

        follow_up = rest if rest else f"<b>{_esc(get_proto_section_title(section_key, lang))}</b>"
        await context.bot.send_message(
            chat_id=message.chat.id,
            text=follow_up,
            parse_mode="HTML",
            reply_markup=section_keyboard,
        )

    except Exception:
        logger.warning("Failed to send section media, falling back to text")
        if text:
            await _render_text(query, context, text, section_keyboard, lang)
