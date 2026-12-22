"""Topic Editor handler for Takhedrology bot.

Generic editor that works for every module.
Flow:
  /editor or admin.content.edit → topic list → select topic → section menu → edit section → save → back to menu

The editor never hardcodes any module-specific section.
It loads sections dynamically from module_sections.py via the topic's module slug.
"""

from __future__ import annotations

import html
import logging

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)
from src.utils.content import capture_content, render_stored_content
from src.handlers.content_editing import build_content_edit_prompt
from src.config.module_sections import (
    get_section_title,
    get_sections_for_module,
)
from src.config.settings import settings
import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.keyboards.admin import get_admin_content_keyboard
from src.keyboards.editor import (
    build_editor_header,
    get_delete_confirm_keyboard,
    get_drug_detail_keyboard,
    get_editor_section_menu_keyboard,
    get_mcq_confirm_keyboard,
    get_mcq_detail_keyboard,
    get_mcqs_list_keyboard,
    get_media_delete_confirm_keyboard,
    get_media_list_keyboard,
    get_media_preview_keyboard,
    get_preview_keyboard,
    get_refs_list_keyboard,
    get_topic_list_keyboard,
)
from src.repositories.media_repository import MediaRepository
from src.services.media_service import MediaService
from src.services.topic_editor_service import TopicEditorService
from src.states.editor import EditorState

logger = logging.getLogger(__name__)


def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("language_code", "en")


def _markup_buttons(markup) -> list | None:
    """Flatten an InlineKeyboardMarkup into a comparable structure.

    Returns None when the object cannot be parsed, which signals "unknown" —
    callers then proceed with the edit (safe default).
    """
    try:
        return [
            [
                (button.text, button.callback_data, button.url)
                for button in row
            ]
            for row in markup.inline_keyboard
        ]
    except (AttributeError, TypeError):
        return None


def _message_unchanged(query, text: str, reply_markup) -> bool:
    """True when the proposed edit equals what is already on the message.

    Telegram rejects ``editMessageText`` whose content and reply markup are
    identical to the current message ("Message is not modified"). Comparing
    before editing avoids that BadRequest for repeat callbacks (e.g. clicking
    Publish twice) without swallowing the exception.
    """
    message = query.message
    if message is None:
        return False
    try:
        if message.text != text:
            return False
    except AttributeError:
        return False
    current_buttons = _markup_buttons(message.reply_markup)
    if current_buttons is None:
        return False
    return current_buttons == _markup_buttons(reply_markup)


async def _edit_message_if_changed(
    query,
    *,
    text: str,
    parse_mode: str | None = None,
    reply_markup=None,
) -> None:
    """Edit the message, skipping the call when nothing would change."""
    if _message_unchanged(query, text, reply_markup):
        return
    await query.edit_message_text(
        text=text,
        parse_mode=parse_mode,
        reply_markup=reply_markup,
    )


async def _build_drug_editor_rows(
    topic_id: int, lang: str
) -> list[list[InlineKeyboardButton]]:
    """Build the drugs-module extra editor row (drug details only)."""
    from src.repositories.drug_detail_repository import DrugDetailRepository

    async with database_engine.async_session_factory() as session:
        drug_repo = DrugDetailRepository(session)
        drug_detail = await drug_repo.get_by_topic_id(topic_id)

    drug_icon = "✅" if drug_detail else "⬜"
    return [
        [
            InlineKeyboardButton(
                f"{drug_icon} 💊 Drug Details",
                callback_data=f"editor.sec:{topic_id}:drug_detail",
            )
        ],
    ]


async def _build_section_menu_text_and_keyboard(
    service: TopicEditorService,
    topic_id: int,
    lang: str,
) -> tuple[str, object]:
    """Load topic + sections, build header + keyboard. Reused by multiple handlers."""
    topic = await service.get_topic_with_status(topic_id)
    saved_keys = await service.get_saved_keys(topic_id)
    module_slug = topic.module.slug
    sections_def = get_sections_for_module(module_slug)
    completion = service.calculate_completion(saved_keys, module_slug)

    header = build_editor_header(topic, completion, lang=lang)
    keyboard = get_editor_section_menu_keyboard(
        topic_id, sections_def, saved_keys, completion, lang=lang,
        published=topic.is_published,
    )

    # For drugs module, add drug_detail + short description buttons at the top
    if module_slug == "drugs":
        drug_rows = await _build_drug_editor_rows(topic_id, lang)
        keyboard = InlineKeyboardMarkup([*drug_rows, *keyboard.inline_keyboard])

    return header, keyboard


# ── Entry: show topic list ────────────────────────────────────────

async def editor_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle callback that enters the editor — show all topics."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topics = await service.get_all_topics()

        if not topics:
            await query.edit_message_text(
                text=t(Keys.EDITOR_NO_TOPICS, lang=lang),
                reply_markup=get_admin_content_keyboard(lang=lang),
            )
            return ConversationHandler.END

        keyboard = get_topic_list_keyboard(topics, lang=lang)
        await query.edit_message_text(
            text=t(Keys.EDITOR_SELECT_TOPIC, lang=lang),
            reply_markup=keyboard,
        )
        return EditorState.TOPIC_LIST

    except Exception:
        logger.exception("Error loading topic list for editor")
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return ConversationHandler.END


# ── Topic selected → show section menu ────────────────────────────

async def topic_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor:ID' — show section menu for the topic."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topic = await service.get_topic_with_status(topic_id)

            if not topic:
                await query.edit_message_text(
                    text=t(Keys.ERROR_NOT_FOUND, lang=lang),
                    reply_markup=get_admin_content_keyboard(lang=lang),
                )
                return ConversationHandler.END

            saved_keys = await service.get_saved_keys(topic_id)

        module_slug = topic.module.slug

        context.user_data["editor_topic_id"] = topic_id
        context.user_data["editor_topic_title"] = topic.title
        context.user_data["editor_module_slug"] = module_slug

        sections_def = get_sections_for_module(module_slug)
        completion = service.calculate_completion(saved_keys, module_slug)

        header = build_editor_header(topic, completion, lang=lang)
        keyboard = get_editor_section_menu_keyboard(
            topic_id, sections_def, saved_keys, completion, lang=lang,
            published=topic.is_published,
        )

        # For drugs module, add drug_detail + short description buttons at the top
        if module_slug == "drugs":
            drug_rows = await _build_drug_editor_rows(topic_id, lang)
            keyboard = InlineKeyboardMarkup([*drug_rows, *keyboard.inline_keyboard])

        await query.edit_message_text(
            text=header, parse_mode="Markdown", reply_markup=keyboard,
        )
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading topic %d for editor", topic_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return ConversationHandler.END


# ── Section selected → show current content and prompt ────────────

async def section_selected(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.sec:ID:KEY' — show section content and ask for edit."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.sec:", "").split(":", 1)
    topic_id = int(parts[0])
    section_key = parts[1]

    module_slug = context.user_data.get("editor_module_slug", "")

    context.user_data["editor_topic_id"] = topic_id
    context.user_data["editor_section_key"] = section_key

    # Media section → enter media management flow
    if section_key == "media":
        try:
            async with database_engine.async_session_factory() as session:
                repo = MediaRepository(session)
                media_svc = MediaService(repo)
                media_links = await media_svc.get_topic_media(topic_id)

            topic_title = context.user_data.get("editor_topic_title", "")

            if not media_links:
                text = t(Keys.EDITOR_MEDIA_EMPTY, lang=lang)
            else:
                count = len(media_links)
                text = t(Keys.EDITOR_MEDIA_TITLE, lang=lang, title=_esc(topic_title), count=count)

                lines: list[str] = []
                for i, item in enumerate(media_links):
                    media = item["media"]
                    is_cover = item["is_cover"]
                    icon = {
                        "image": "🖼", "video": "🎬", "pdf": "📄", "audio": "🔊",
                    }.get(media.media_type, "📎")
                    cover_badge = " ⭐" if is_cover else ""
                    name = _esc((media.original_filename or media.file_name or media.title)[:25])
                    size = media.file_size_display
                    lines.append(f"{icon} {i + 1}. {name}{cover_badge} ({size})")
                text += "\n\n" + "\n".join(lines)

            keyboard = get_media_list_keyboard(topic_id, media_links, lang=lang)

            await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
            return EditorState.SECTION_MENU

        except Exception:
            logger.exception("Error loading media for topic %d", topic_id)
            await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
            return ConversationHandler.END

    # References section → enter references management flow
    if section_key == "references":
        return await _show_refs_list(topic_id, query, lang, context)

    # MCQs section → enter MCQ management flow
    if section_key == "mcqs":
        return await _show_mcqs_list(topic_id, query, lang, context)

    # Drug detail section (drugs module only) → enter drug detail edit flow
    if section_key == "drug_detail":
        return await _show_drug_detail(topic_id, query, lang, context)

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            raw_content = await service.get_section_content(topic_id, section_key)

        section_title = get_section_title(section_key, module_slug, lang)

        buttons = [
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]

        # Shared global text: current content (rendered via the global pipeline)
        # + the standard edit prompt (see src.handlers.content_editing).
        text = build_content_edit_prompt(title=section_title, stored=raw_content, lang=lang)

        await query.edit_message_text(
            text=text,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        return EditorState.AWAIT_CONTENT

    except Exception:
        logger.exception("Error loading section '%s' for topic %d", section_key, topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── User sent new content → save and return to section menu ───────

async def receive_content(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle text message — save section content and return to menu."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    text = update.message.text
    if not text or not text.strip():
        return EditorState.AWAIT_CONTENT

    topic_id = context.user_data.get("editor_topic_id")
    section_key = context.user_data.get("editor_section_key")
    module_slug = context.user_data.get("editor_module_slug", "")
    lang = _get_user_lang(context)

    if not topic_id or not section_key:
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            stripped = text.strip()
            stored = capture_content(text, stripped, update.message.entities or [])
            await service.save_section(topic_id, section_key, stored)

        # If the admin came from the reading view (proto), return there directly
        if context.user_data.pop("editor_from_proto", False):
            from src.handlers.proto import build_reading_view_data

            lang = _get_user_lang(context)
            saved_label = t(
                Keys.EDITOR_SECTION_SAVED, lang=lang,
                title=get_section_title(section_key, module_slug, lang),
            )
            await update.message.reply_text(text=saved_label)

            view = await build_reading_view_data(topic_id, lang, is_admin=True)
            if view:
                view_text, view_keyboard = view
                await update.message.reply_text(
                    text=view_text, parse_mode="HTML", reply_markup=view_keyboard,
                )

            context.user_data.pop("editor_topic_id", None)
            context.user_data.pop("editor_topic_title", None)
            context.user_data.pop("editor_section_key", None)
            context.user_data.pop("editor_module_slug", None)
            return ConversationHandler.END

        header, keyboard = await _build_section_menu_text_and_keyboard(
            service, topic_id, lang,
        )

        saved_label = t(
            Keys.EDITOR_SECTION_SAVED, lang=lang,
            title=get_section_title(section_key, module_slug, lang),
        )

        await update.message.reply_text(
            text=f"{saved_label}\n\n{header}",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error saving section '%s' for topic %d", section_key, topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Save Draft (returns to section menu) ──────────────────────────

async def save_draft(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.save:ID' — reload section menu."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.save:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            header, keyboard = await _build_section_menu_text_and_keyboard(
                service, topic_id, lang,
            )

        await query.edit_message_text(
            text=header, parse_mode="Markdown", reply_markup=keyboard,
        )
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error reloading section menu for topic %d", topic_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return ConversationHandler.END


# ── Publish topic ─────────────────────────────────────────────────

async def publish_topic(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.pub:ID' — validate and publish if eligible."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.pub:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topic = await service.get_topic_with_status(topic_id)

            if not topic:
                await query.edit_message_text(
                    text=t(Keys.ERROR_NOT_FOUND, lang=lang),
                    reply_markup=get_admin_content_keyboard(lang=lang),
                )
                return ConversationHandler.END

            saved_keys = await service.get_saved_keys(topic_id)
            module_slug = topic.module.slug
            completion = service.calculate_completion(saved_keys, module_slug)

            if not service.can_publish(saved_keys, module_slug):
                sections_def = get_sections_for_module(module_slug)
                required_keys = {s["key"] for s in sections_def} & {
                    "general_info", "indications", "contraindications", "dosage",
                }
                missing_keys = required_keys - saved_keys
                missing_list = "\n".join(
                    f"  • {get_section_title(k, module_slug, lang)}"
                    for k in sorted(missing_keys)
                )

                blocked_text = t(
                    Keys.EDITOR_PUBLISH_BLOCKED, lang=lang,
                    percentage=completion, missing=missing_list,
                )

                header, keyboard = await _build_section_menu_text_and_keyboard(
                    service, topic_id, lang,
                )

                await _edit_message_if_changed(
                    query,
                    text=f"{blocked_text}\n\n{header}",
                    parse_mode="Markdown",
                    reply_markup=keyboard,
                )
                return EditorState.SECTION_MENU

            published = await service.publish_topic(topic_id)
            if not published:
                await query.edit_message_text(
                    text=t(Keys.ERROR_GENERAL, lang=lang),
                    reply_markup=get_admin_content_keyboard(lang=lang),
                )
                return ConversationHandler.END

            header, keyboard = await _build_section_menu_text_and_keyboard(
                service, topic_id, lang,
            )

        success_text = t(Keys.EDITOR_PUBLISH_SUCCESS, lang=lang, title=topic.title)

        await _edit_message_if_changed(
            query,
            text=f"{success_text}\n\n{header}",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error publishing topic %d", topic_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return ConversationHandler.END


# ── Unpublish topic ─────────────────────────────────────────────


async def unpublish_topic(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.unpub:ID' — unpublish a published topic back to draft."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.unpub:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            unpublished = await service.unpublish_topic(topic_id)

            if not unpublished:
                await query.edit_message_text(
                    text=t(Keys.ERROR_GENERAL, lang=lang),
                    reply_markup=get_admin_content_keyboard(lang=lang),
                )
                return ConversationHandler.END

            header, keyboard = await _build_section_menu_text_and_keyboard(
                service, topic_id, lang,
            )

        success_text = t(Keys.EDITOR_UNPUBLISH_SUCCESS, lang=lang, title=context.user_data.get("editor_topic_title", ""))

        await query.edit_message_text(
            text=f"{success_text}\n\n{header}",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error unpublishing topic %d", topic_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return ConversationHandler.END


# ── Delete topic (show confirmation) ──────────────────────────────

async def delete_topic(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.del:ID' — show delete confirmation."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.del:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topic = await service.get_topic_with_status(topic_id)

        if not topic:
            await query.edit_message_text(
                text=t(Keys.ERROR_NOT_FOUND, lang=lang),
                reply_markup=get_admin_content_keyboard(lang=lang),
            )
            return ConversationHandler.END

        text = t(Keys.EDITOR_DELETE_CONFIRM_TITLE, lang=lang, title=topic.title)
        keyboard = get_delete_confirm_keyboard(topic_id, lang=lang)

        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.DELETE_CONFIRM

    except Exception:
        logger.exception("Error showing delete confirmation for topic %d", topic_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return ConversationHandler.END


# ── Delete confirmed ──────────────────────────────────────────────

async def delete_confirmed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.del_ok:ID' — delete topic and return to list."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.del_ok:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            deleted = await service.delete_topic(topic_id)

        if not deleted:
            await query.edit_message_text(
                text=t(Keys.ERROR_NOT_FOUND, lang=lang),
                reply_markup=get_admin_content_keyboard(lang=lang),
            )
            return ConversationHandler.END

        await query.edit_message_text(
            text=t(Keys.EDITOR_DELETE_SUCCESS, lang=lang),
        )

        # Return to topic list
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topics = await service.get_all_topics()

        if not topics:
            await query.edit_message_text(
                text=t(Keys.EDITOR_NO_TOPICS, lang=lang),
                reply_markup=get_admin_content_keyboard(lang=lang),
            )
            return ConversationHandler.END

        keyboard = get_topic_list_keyboard(topics, lang=lang)
        await query.edit_message_text(
            text=t(Keys.EDITOR_SELECT_TOPIC, lang=lang),
            reply_markup=keyboard,
        )
        return EditorState.TOPIC_LIST

    except Exception:
        logger.exception("Error deleting topic %d", topic_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return ConversationHandler.END


# ── Preview ───────────────────────────────────────────────────────

async def preview_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.preview:ID' — show read-only preview of draft content."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.preview:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topic = await service.get_topic_with_status(topic_id)

            if not topic:
                await query.edit_message_text(
                    text=t(Keys.ERROR_NOT_FOUND, lang=lang),
                    reply_markup=get_admin_content_keyboard(lang=lang),
                )
                return ConversationHandler.END

            saved_keys = await service.get_saved_keys(topic_id)

        module_slug = topic.module.slug
        sections_def = get_sections_for_module(module_slug)

        # Build preview text
        lines: list[str] = []
        lines.append(t(Keys.EDITOR_PREVIEW_TITLE, lang=lang))
        lines.append(f"📖 <b>{_esc(topic.title)}</b>")
        if topic.description:
            lines.append(f"\n{_esc(topic.description)}")
        lines.append("")

        has_content = False
        for section in sections_def:
            key = section["key"]
            if key not in saved_keys:
                continue

            async with database_engine.async_session_factory() as session:
                service = TopicEditorService(session)
                raw_content = await service.get_section_content(topic_id, key)
                content = render_stored_content(raw_content)

            if content:
                has_content = True
                section_title = get_section_title(key, module_slug, lang)
                lines.append(f"<b>{section_title}</b>")
                lines.append(content)
                lines.append("")

        if not has_content:
            lines.append(t(Keys.EDITOR_PREVIEW_EMPTY, lang=lang))

        text = "\n".join(lines)
        keyboard = get_preview_keyboard(topic_id, lang=lang)

        await query.edit_message_text(
            text=text, parse_mode="HTML", reply_markup=keyboard,
        )
        return EditorState.PREVIEW

    except Exception:
        logger.exception("Error building preview for topic %d", topic_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=get_admin_content_keyboard(lang=lang),
        )
        return ConversationHandler.END


# ── Back to topic list ────────────────────────────────────────────

async def back_to_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.list' — return to topic list."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topics = await service.get_all_topics()

        if not topics:
            await query.edit_message_text(
                text=t(Keys.EDITOR_NO_TOPICS, lang=lang),
                reply_markup=get_admin_content_keyboard(lang=lang),
            )
            return ConversationHandler.END

        keyboard = get_topic_list_keyboard(topics, lang=lang)
        await query.edit_message_text(
            text=t(Keys.EDITOR_SELECT_TOPIC, lang=lang),
            reply_markup=keyboard,
        )
        return EditorState.TOPIC_LIST

    except Exception:
        logger.exception("Error reloading topic list")
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Cancel ────────────────────────────────────────────────────────

async def editor_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle back_to_menu or /cancel — exit editor."""
    if update.callback_query:
        query = update.callback_query
        await query.answer()
        lang = _get_user_lang(context)

        # If the admin came from the reading view (proto), return there
        if context.user_data.pop("editor_from_proto", False):
            topic_id = context.user_data.get("editor_topic_id")
            if topic_id:
                from src.handlers.proto import build_reading_view_data
                view = await build_reading_view_data(topic_id, lang, is_admin=True)
                if view:
                    view_text, view_keyboard = view
                    await query.edit_message_text(
                        text=view_text, parse_mode="HTML", reply_markup=view_keyboard,
                    )
                    context.user_data.pop("editor_topic_id", None)
                    context.user_data.pop("editor_topic_title", None)
                    context.user_data.pop("editor_section_key", None)
                    context.user_data.pop("editor_module_slug", None)
                    return ConversationHandler.END

        from src.keyboards.main_menu import get_main_menu_keyboard
        await query.edit_message_text(
            text=t(Keys.WELCOME_MESSAGE, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
    elif update.message:
        lang = _get_user_lang(context)
        await update.message.reply_text(t(Keys.COMMON_CANCEL, lang=lang))

    context.user_data.pop("editor_topic_id", None)
    context.user_data.pop("editor_topic_title", None)
    context.user_data.pop("editor_section_key", None)
    context.user_data.pop("editor_module_slug", None)
    return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# Media Library handlers
# ═══════════════════════════════════════════════════════════════════

def _esc(text: str) -> str:
    """Escape user-derived text for Telegram HTML-formatted messages."""
    return html.escape(text, quote=True)


async def _load_section_names_for_media(
    session, topic_id: int, media_links: list[dict]
) -> tuple[dict[int, str], dict[int, int]]:
    """Load section names for each media item.

    Returns:
        name_map: media_id -> section display name
        id_map: media_id -> section_id (topic_sections.id)
    """
    from src.repositories.section_media_repository import SectionMediaRepository
    from src.repositories.topic_section_repository import TopicSectionRepository
    from src.config.module_sections import get_sections_for_module

    sm_repo = SectionMediaRepository(session)
    ts_repo = TopicSectionRepository(session)

    # Get topic's module slug for section title lookup
    topic = await ts_repo.get_topic(topic_id)
    module_slug = topic.module.slug if topic and topic.module else ""

    # Get all sections for this topic (to look up IDs by key)
    topic_sections = await ts_repo.get_sections(topic_id)
    id_by_key = {s.section_key: s.id for s in topic_sections}

    # Get section definitions for this module
    sections_def = get_sections_for_module(module_slug)
    title_by_key = {s["key"]: t(s["title_key"], lang="en") for s in sections_def}

    name_map: dict[int, str] = {}
    id_map: dict[int, int] = {}
    for item in media_links:
        media = item["media"]
        sec_id = await sm_repo.get_section_for_media(media.id)
        if sec_id is not None:
            id_map[media.id] = sec_id
            # Reverse lookup: find section_key from section_id
            for key, sid in id_by_key.items():
                if sid == sec_id:
                    name_map[media.id] = title_by_key.get(key, key)
                    break
            else:
                name_map[media.id] = f"Section {sec_id}"
    return name_map, id_map

async def media_list_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.list:TOPIC_ID' — show media list."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.med.list:", ""))

    context.user_data["editor_topic_id"] = topic_id

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)
            media_links = await media_svc.get_topic_media(topic_id)
            section_names, _section_ids = await _load_section_names_for_media(session, topic_id, media_links)

        topic_title = context.user_data.get("editor_topic_title", "")

        if not media_links:
            text = t(Keys.EDITOR_MEDIA_EMPTY, lang=lang)
        else:
            count = len(media_links)
            text = t(Keys.EDITOR_MEDIA_TITLE, lang=lang, title=_esc(topic_title), count=count)

            lines: list[str] = []
            for i, item in enumerate(media_links):
                media = item["media"]
                is_cover = item["is_cover"]
                icon = {
                    "image": "🖼", "video": "🎬", "pdf": "📄", "audio": "🔊",
                }.get(media.media_type, "📎")
                cover_badge = " ⭐" if is_cover else ""
                name = _esc((media.original_filename or media.file_name or media.title)[:25])
                size = media.file_size_display
                sec = section_names.get(media.id)
                sec_badge = f" [{sec}]" if sec else ""
                lines.append(f"{icon} {i + 1}. {name}{cover_badge}{sec_badge} ({size})")
            text += "\n\n" + "\n".join(lines)

        keyboard = get_media_list_keyboard(topic_id, media_links, lang=lang, section_names=section_names)

        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading media for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: upload request ────────────────────────────────────────

async def media_upload_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.upload:TOPIC_ID' — prompt user to send a file."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.med.upload:", ""))

    context.user_data["editor_topic_id"] = topic_id

    max_size = settings.media_max_size_mb
    text = t(Keys.EDITOR_MEDIA_UPLOAD_PROMPT, lang=lang, max_size=max_size)

    await query.edit_message_text(
        text=text, parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAITING_MEDIA


# ── Media: receive file upload ───────────────────────────────────

async def media_receive_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle incoming file messages (photo, video, document) — download and store."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    topic_id = context.user_data.get("editor_topic_id")
    lang = _get_user_lang(context)

    if not topic_id:
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END

    # Determine file info from message type
    file_id = None
    original_filename = None
    mime_type = None

    if update.message.photo:
        # Photos: use the largest version
        photo = update.message.photo[-1]
        file_id = photo.file_id
        original_filename = f"photo_{photo.file_unique_id}.jpg"
        mime_type = "image/jpeg"
    elif update.message.video:
        video = update.message.video
        file_id = video.file_id
        original_filename = video.file_name or f"video_{video.file_unique_id}.mp4"
        mime_type = video.mime_type or "video/mp4"
    elif update.message.document:
        doc = update.message.document
        file_id = doc.file_id
        original_filename = doc.file_name or f"document_{doc.file_unique_id}"
        mime_type = doc.mime_type
    else:
        await update.message.reply_text(
            text=t(Keys.EDITOR_MEDIA_INVALID, lang=lang),
        )
        return EditorState.AWAITING_MEDIA

    # Check max file size (approximate from Telegram file_size)
    max_bytes = settings.media_max_size_mb * 1024 * 1024
    file_size_approx = getattr(
        update.message.photo[-1] if update.message.photo else
        update.message.video or update.message.document,
        'file_size', None,
    )
    if file_size_approx and file_size_approx > max_bytes:
        from src.keyboards.editor import get_media_list_keyboard
        size_mb = f"{file_size_approx / (1024 * 1024):.1f}"
        text = t(Keys.EDITOR_MEDIA_TOO_LARGE, lang=lang, size=f"{size_mb} MB", max_size=settings.media_max_size_mb)
        await update.message.reply_text(text=text)
        # Return to media list
        return await _return_to_media_list(topic_id, update, context, lang)

    try:
        user_id = update.effective_user.id
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)

            # Get internal user ID
            from src.repositories.admin_repository import AdminRepository
            admin_repo = AdminRepository(session)
            admin_user = await admin_repo.get_user_by_telegram_id(user_id)
            uploaded_by = admin_user.id if admin_user else None

            media_id = await media_svc.download_from_telegram(
                context.bot,
                file_id,
                original_filename=original_filename,
                mime_type=mime_type,
                uploaded_by=uploaded_by,
            )

            await media_svc.attach_to_topic(topic_id, media_id)
            await session.commit()

        # Show success and return to media list
        return await _return_to_media_list(topic_id, update, context, lang)

    except Exception:
        logger.exception("Error downloading media for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def _return_to_media_list(
    topic_id: int, update: Update, context: ContextTypes.DEFAULT_TYPE, lang: str,
) -> int:
    """Helper: after upload, show the updated media list."""
    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)
            media_links = await media_svc.get_topic_media(topic_id)
            section_names, _section_ids = await _load_section_names_for_media(session, topic_id, media_links)

        topic_title = context.user_data.get("editor_topic_title", "")

        if not media_links:
            text = t(Keys.EDITOR_MEDIA_EMPTY, lang=lang)
        else:
            count = len(media_links)
            text = t(Keys.EDITOR_MEDIA_TITLE, lang=lang, title=_esc(topic_title), count=count)

            lines: list[str] = []
            for i, item in enumerate(media_links):
                media = item["media"]
                is_cover = item["is_cover"]
                icon = {
                    "image": "🖼", "video": "🎬", "pdf": "📄", "audio": "🔊",
                }.get(media.media_type, "📎")
                cover_badge = " ⭐" if is_cover else ""
                name = _esc((media.original_filename or media.file_name or media.title)[:25])
                size = media.file_size_display
                sec = section_names.get(media.id)
                sec_badge = f" [{sec}]" if sec else ""
                lines.append(f"{icon} {i + 1}. {name}{cover_badge}{sec_badge} ({size})")
            text += "\n\n" + "\n".join(lines)

        keyboard = get_media_list_keyboard(topic_id, media_links, lang=lang, section_names=section_names)

        await update.message.reply_text(
            text=text, parse_mode="HTML", reply_markup=keyboard,
        )
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error reloading media list for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: set cover ─────────────────────────────────────────────

async def media_set_cover(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.cover:TOPIC_ID:MEDIA_ID' — toggle cover image."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.cover:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)

            # Check if already cover
            existing_link = await repo.get_media_link(topic_id, media_id)
            if existing_link and existing_link.get("is_cover"):
                await media_svc.unset_cover(topic_id)
            else:
                success = await media_svc.set_cover_image(topic_id, media_id)
                if not success:
                    await query.answer("Only images can be cover.", show_alert=True)
                    return EditorState.SECTION_MENU

            await session.commit()

        return await _return_to_media_list_cb(topic_id, query, lang)

    except Exception:
        logger.exception("Error setting cover for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: move up ───────────────────────────────────────────────

async def media_move_up(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.up:TOPIC_ID:MEDIA_ID' — move media one position up."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.up:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)
            await media_svc.move_up(topic_id, media_id)
            await session.commit()

        return await _return_to_media_list_cb(topic_id, query, lang)

    except Exception:
        logger.exception("Error moving media up for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: move down ─────────────────────────────────────────────

async def media_move_down(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.down:TOPIC_ID:MEDIA_ID' — move media one position down."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.down:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)
            await media_svc.move_down(topic_id, media_id)
            await session.commit()

        return await _return_to_media_list_cb(topic_id, query, lang)

    except Exception:
        logger.exception("Error moving media down for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: SWAP reorder ───────────────────────────────────────────

async def _render_media_reorder(update, context, topic_id: int) -> int:
    """Render the media now rendered in the reorder flow."""
    query = update.callback_query
    lang = _get_user_lang(context)
    state = context.user_data.get("editor_media_reorder", {})
    a_id = state.get("a_id")

    async with database_engine.async_session_factory() as session:
        repo = MediaRepository(session)
        media_svc = MediaService(repo)
        media_links = await media_svc.get_topic_media(topic_id)

    if not media_links:
        await query.edit_message_text(
            text=t(Keys.EDITOR_MEDIA_EMPTY, lang=lang),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data=f"editor:{topic_id}")]
            ]),
        )
        return _return_to_media_list_cb(topic_id, query, lang)

    rows: list[list[InlineKeyboardButton]] = []
    for i, item in enumerate(media_links):
        media = item["media"]
        icon = {
            "image": "🖼", "video": "🎬", "pdf": "📄", "audio": "🔊",
        }.get(media.media_type, "📎")
        name = (media.original_filename or media.file_name or media.title)[:25]
        label = f"{icon} {i + 1}. {name}"
        if media.id == a_id:
            label = f"▶ {label}"
        rows.append([
            InlineKeyboardButton(label, callback_data=f"editor.med.pick:{topic_id}:{media.id}")
        ])

    rows.append([
        InlineKeyboardButton(t(Keys.COMMON_CANCEL, lang=lang), callback_data=f"editor.med.list:{topic_id}")
    ])

    if a_id is None:
        text = t(Keys.ADMIN_REORDER_TITLE, lang=lang)
    else:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            a_media = await repo.get_media_by_id(a_id)
        a_name = (a_media.original_filename or a_media.file_name or a_media.title) if a_media else a_id
        text = t(Keys.ADMIN_REORDER_PROMPT_A, lang=lang, a=a_name)

    await query.edit_message_text(
        text=text,
        parse_mode="Markdown",
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return ConversationHandler.END


async def media_reorder_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.reorder:TOPIC_ID' — start the SWAP reorder flow."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    topic_id = int(query.data.replace("editor.med.reorder:", ""))
    context.user_data["editor_media_reorder"] = {"topic_id": topic_id, "a_id": None}
    await _render_media_reorder(update, context, topic_id)
    return ConversationHandler.END


async def media_reorder_pick(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.pick:TOPIC_ID:MEDIA_ID' — select item A, then B to swap."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.pick:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    state = context.user_data.get("editor_media_reorder", {})
    if state.get("topic_id") != topic_id:
        state = {"topic_id": topic_id, "a_id": None}

    if state.get("a_id") is None:
        state["a_id"] = media_id
        context.user_data["editor_media_reorder"] = state
        return await _render_media_reorder(update, context, topic_id)

    a_id = state.get("a_id")
    if media_id == a_id:
        await query.answer(text=t(Keys.ADMIN_REORDER_SELECTED, lang=lang), show_alert=True)
        return ConversationHandler.END

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)
            await media_svc.swap(topic_id, a_id, media_id)
            await session.commit()
    except Exception:
        logger.exception("Error swapping media for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END

    context.user_data.pop("editor_media_reorder", None)
    return await _return_to_media_list_cb(topic_id, query, lang)


# ── Media: delete confirmation ───────────────────────────────────

async def media_delete_request(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.del:TOPIC_ID:MEDIA_ID' — show dual delete options."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.del:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media = await repo.get_media_by_id(media_id)

        if not media:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return ConversationHandler.END

        filename = media.original_filename or media.file_name or media.title
        text = t(Keys.EDITOR_MEDIA_DELETE_PROMPT, lang=lang, filename=_esc(filename))
        keyboard = get_media_delete_confirm_keyboard(
            topic_id, media_id, filename=filename, lang=lang,
        )

        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        return EditorState.DELETE_CONFIRM

    except Exception:
        logger.exception("Error showing media delete confirmation")
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: remove from topic only ────────────────────────────────

async def media_remove_from_topic(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.remove:TOPIC_ID:MEDIA_ID' — remove junction only.

    The media record stays in the library. Can be re-attached later.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.remove:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)

            # Get filename before removal
            media = await media_svc.get_media_by_id(media_id)
            filename = (media.original_filename or media.file_name or media.title) if media else ""

            await media_svc.remove_from_topic(topic_id, media_id)
            await session.commit()

        return await _return_to_media_list_cb(topic_id, query, lang)

    except Exception:
        logger.exception("Error removing media %d from topic %d", media_id, topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: delete permanently ────────────────────────────────────

async def media_purge_permanently(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.purge:TOPIC_ID:MEDIA_ID' — show usage info before permanent delete.

    If media is used by other topics, warn the admin.
    Then show final confirmation.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.purge:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media = await repo.get_media_by_id(media_id)

            if not media:
                await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
                return ConversationHandler.END

            filename = media.original_filename or media.file_name or media.title

            # Get usage info
            usage_count = await repo.count_topics_using_media(media_id)
            usage_topics = await repo.get_topics_using_media(media_id)

        # Build usage info message
        usage_lines: list[str] = []
        usage_lines.append(
            t(Keys.EDITOR_MEDIA_DELETE_PERM_PROMPT, lang=lang, filename=_esc(filename))
        )

        if usage_count > 1:
            usage_lines.append("")
            usage_lines.append(f"⚠️ <b>This media is used by {usage_count} topics:</b>")
            for topic in usage_topics[:10]:
                module_name = topic.module.display_name if topic.module else ""
                usage_lines.append(f"  • {_esc(topic.title)} ({_esc(module_name)})")
            if usage_count > 10:
                usage_lines.append(f"  ... and {usage_count - 10} more")
            usage_lines.append("")
            usage_lines.append("Deleting will remove it from <b>all</b> these topics.")

        text = "\n".join(usage_lines)

        # Final confirmation keyboard
        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "🗑 Yes, Delete Permanently",
                    callback_data=f"editor.med.purge_ok:{topic_id}:{media_id}",
                ),
            ],
            [
                InlineKeyboardButton(
                    t(Keys.COMMON_CANCEL, lang=lang),
                    callback_data=f"editor.med.list:{topic_id}",
                ),
            ],
        ])

        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        return EditorState.DELETE_CONFIRM

    except Exception:
        logger.exception("Error showing media usage for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: purge confirmed ───────────────────────────────────────

async def media_purge_confirmed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.purge_ok:TOPIC_ID:MEDIA_ID' — execute permanent delete."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.purge_ok:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)

            # Get filename before deletion
            media = await media_svc.get_media_by_id(media_id)
            filename = (media.original_filename or media.file_name or media.title) if media else ""

            # Remove from all topics
            usage_topics = await repo.get_topics_using_media(media_id)
            for topic in usage_topics:
                await media_svc.remove_from_topic(topic.id, media_id)

            # Soft-delete the media record
            await media_svc.delete_media(media_id)
            await session.commit()

        return await _return_to_media_list_cb(topic_id, query, lang)

    except Exception:
        logger.exception("Error purging media %d", media_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Media: preview ───────────────────────────────────────────────

async def media_preview(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.preview:TOPIC_ID:MEDIA_ID' — show media info."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.preview:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media = await repo.get_media_by_id(media_id)

        if not media:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return ConversationHandler.END

        filename = media.original_filename or media.file_name or media.title
        media_type_label = media.media_type.capitalize()
        size = media.file_size_display

        text = t(
            Keys.EDITOR_MEDIA_PREVIEW_TITLE, lang=lang,
            filename=_esc(filename), type=media_type_label, size=size,
        )
        keyboard = get_media_preview_keyboard(topic_id, media_id, lang=lang)

        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error previewing media %d", media_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Helper: return to media list from callback ────────────────────

async def _return_to_media_list_cb(
    topic_id: int, query, lang: str,
) -> int:
    """Helper: rebuild and display media list from a callback query."""
    try:
        async with database_engine.async_session_factory() as session:
            repo = MediaRepository(session)
            media_svc = MediaService(repo)
            media_links = await media_svc.get_topic_media(topic_id)
            section_names, _section_ids = await _load_section_names_for_media(session, topic_id, media_links)

            # Get topic title
            from src.services.topic_editor_service import TopicEditorService
            editor_svc = TopicEditorService(session)
            topic = await editor_svc.get_topic_with_status(topic_id)
            topic_title = topic.title if topic else ""

        if not media_links:
            text = t(Keys.EDITOR_MEDIA_EMPTY, lang=lang)
        else:
            count = len(media_links)
            text = t(Keys.EDITOR_MEDIA_TITLE, lang=lang, title=_esc(topic_title), count=count)

            lines: list[str] = []
            for i, item in enumerate(media_links):
                media = item["media"]
                is_cover = item["is_cover"]
                icon = {
                    "image": "🖼", "video": "🎬", "pdf": "📄", "audio": "🔊",
                }.get(media.media_type, "📎")
                cover_badge = " ⭐" if is_cover else ""
                name = _esc((media.original_filename or media.file_name or media.title)[:25])
                size = media.file_size_display
                sec = section_names.get(media.id)
                sec_badge = f" [{sec}]" if sec else ""
                lines.append(f"{icon} {i + 1}. {name}{cover_badge}{sec_badge} ({size})")
            text += "\n\n" + "\n".join(lines)

        keyboard = get_media_list_keyboard(topic_id, media_links, lang=lang, section_names=section_names)

        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error reloading media list for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# REFERENCES MANAGEMENT
# ═══════════════════════════════════════════════════════════════════

async def _show_refs_list(topic_id: int, query, lang: str, context) -> int:
    """Show references list for a topic."""
    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.reference_repository import ReferenceRepository
            ref_repo = ReferenceRepository(session)
            references = await ref_repo.get_for_topic(topic_id)

        topic_title = context.user_data.get("editor_topic_title", "")

        if not references:
            text = t(Keys.EDITOR_REFS_EMPTY, lang=lang)
        else:
            text = t(Keys.EDITOR_REFS_TITLE, lang=lang, title=topic_title, count=len(references))
            lines: list[str] = []
            for i, ref in enumerate(references, 1):
                lines.append(f"[{i}] {ref.title[:60]}")
                if ref.authors:
                    lines.append(f"    {ref.authors[:40]}")
            text += "\n\n" + "\n".join(lines)

        keyboard = get_refs_list_keyboard(topic_id, references, lang=lang)
        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading references for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def ref_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.ref.add:TOPIC_ID' — start add reference wizard."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.ref.add:", ""))
    context.user_data["editor_topic_id"] = topic_id

    await query.edit_message_text(
        text=t(Keys.EDITOR_REFS_ADD_TITLE_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_REF_TITLE


async def ref_receive_title(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive reference title, prompt for type."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    context.user_data["ref_title"] = update.message.text.strip()

    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.reference_repository import ReferenceRepository
            ref_repo = ReferenceRepository(session)
            ref_types = await ref_repo.get_reference_types()

        if not ref_types:
            # No reference types seeded — skip type selection
            context.user_data["ref_type_id"] = 1
            await update.message.reply_text(
                text=t(Keys.EDITOR_REFS_ADD_AUTHORS_PROMPT, lang=lang),
                reply_markup=InlineKeyboardMarkup([
                    [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
                ]),
            )
            return EditorState.AWAIT_REF_AUTHORS

        lines: list[str] = []
        lines.append(t(Keys.EDITOR_REFS_ADD_TYPE_PROMPT, lang=lang))
        for rt in ref_types:
            lines.append(f"  {rt.id}. {rt.display_name}")
        lines.append("\nSend the number:")

        await update.message.reply_text(
            text="\n".join(lines),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
            ]),
        )
        return EditorState.AWAIT_REF_TYPE

    except Exception:
        logger.exception("Error loading reference types")
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def ref_receive_type(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive reference type, prompt for authors."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    try:
        context.user_data["ref_type_id"] = int(update.message.text.strip())
    except ValueError:
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END

    await update.message.reply_text(
        text=t(Keys.EDITOR_REFS_ADD_AUTHORS_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_REF_AUTHORS


async def ref_receive_authors(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive authors, prompt for journal."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    context.user_data["ref_authors"] = update.message.text.strip()

    await update.message.reply_text(
        text=t(Keys.EDITOR_REFS_ADD_JOURNAL_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_REF_JOURNAL


async def ref_receive_journal(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive journal, prompt for year."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["ref_journal"] = text if text.lower() != "skip" else None

    await update.message.reply_text(
        text=t(Keys.EDITOR_REFS_ADD_YEAR_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_REF_YEAR


async def ref_receive_year(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive year, prompt for DOI."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    try:
        context.user_data["ref_year"] = int(text) if text.lower() != "skip" else None
    except ValueError:
        context.user_data["ref_year"] = None

    await update.message.reply_text(
        text=t(Keys.EDITOR_REFS_ADD_DOI_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_REF_DOI


async def ref_receive_doi(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive DOI, prompt for URL."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["ref_doi"] = text if text.lower() != "skip" else None

    await update.message.reply_text(
        text=t(Keys.EDITOR_REFS_ADD_URL_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_REF_URL


async def ref_receive_url(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive URL, save reference and return to refs list."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["ref_url"] = text if text.lower() != "skip" else None

    topic_id = context.user_data.get("editor_topic_id")

    try:
        async with database_engine.async_session_factory() as session:
            from src.services.reference_service import ReferenceService
            ref_svc = ReferenceService(session)
            ref = await ref_svc.add_reference(
                topic_id=topic_id,
                reference_type_id=context.user_data["ref_type_id"],
                title=context.user_data["ref_title"],
                authors=context.user_data.get("ref_authors"),
                journal=context.user_data.get("ref_journal"),
                year=context.user_data.get("ref_year"),
                doi=context.user_data.get("ref_doi"),
                url=context.user_data.get("ref_url"),
            )

        await update.message.reply_text(
            text=t(Keys.EDITOR_REFS_ADDED, lang=lang, reference=ref.title),
        )

        # Return to refs list
        async with database_engine.async_session_factory() as session:
            from src.repositories.reference_repository import ReferenceRepository
            ref_repo = ReferenceRepository(session)
            references = await ref_repo.get_for_topic(topic_id)

        topic_title = context.user_data.get("editor_topic_title", "")
        text = t(Keys.EDITOR_REFS_TITLE, lang=lang, title=topic_title, count=len(references))
        lines: list[str] = []
        for i, r in enumerate(references, 1):
            lines.append(f"[{i}] {r.title[:60]}")
            if r.authors:
                lines.append(f"    {r.authors[:40]}")
        text += "\n\n" + "\n".join(lines)

        keyboard = get_refs_list_keyboard(topic_id, references, lang=lang)
        await update.message.reply_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error saving reference for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def ref_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.ref.del:TOPIC_ID:REF_ID' — delete a reference."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.ref.del:", "").split(":")
    topic_id = int(parts[0])
    ref_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            from src.services.reference_service import ReferenceService
            ref_svc = ReferenceService(session)
            await ref_svc.remove_reference(ref_id)

        return await _show_refs_list(topic_id, query, lang, context)

    except Exception:
        logger.exception("Error deleting reference %d", ref_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# MCQ MANAGEMENT
# ═══════════════════════════════════════════════════════════════════

async def _show_mcqs_list(topic_id: int, query, lang: str, context) -> int:
    """Show MCQs list for a topic."""
    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.mcq_repository import MCQRepository
            mcq_repo = MCQRepository(session)
            mcqs = await mcq_repo.get_for_topic(topic_id)

        topic_title = context.user_data.get("editor_topic_title", "")

        if not mcqs:
            text = t(Keys.EDITOR_MCQS_EMPTY, lang=lang)
        else:
            text = t(Keys.EDITOR_MCQS_TITLE, lang=lang, title=topic_title, count=len(mcqs))
            lines: list[str] = []
            for i, mcq in enumerate(mcqs, 1):
                q_short = mcq.question[:50] + ("..." if len(mcq.question) > 50 else "")
                lines.append(f"Q{i}. {q_short} [{mcq.correct_answer}]")
            text += "\n\n" + "\n".join(lines)

        keyboard = get_mcqs_list_keyboard(topic_id, mcqs, lang=lang)
        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading MCQs for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def mcq_add_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.mcq.add:TOPIC_ID' — start add MCQ wizard."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.mcq.add:", ""))
    context.user_data["editor_topic_id"] = topic_id

    await query.edit_message_text(
        text=t(Keys.EDITOR_MCQS_ADD_QUESTION_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_MCQ_QUESTION


async def mcq_receive_question(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive question text, prompt for option A."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    context.user_data["mcq_question"] = update.message.text.strip()

    await update.message.reply_text(
        text=t(Keys.EDITOR_MCQS_ADD_OPTION_A_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_MCQ_OPT_A


async def mcq_receive_opt_a(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive option A, prompt for option B."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    context.user_data["mcq_opt_a"] = update.message.text.strip()

    await update.message.reply_text(
        text=t(Keys.EDITOR_MCQS_ADD_OPTION_B_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_MCQ_OPT_B


async def mcq_receive_opt_b(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive option B, prompt for option C."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    context.user_data["mcq_opt_b"] = update.message.text.strip()

    await update.message.reply_text(
        text=t(Keys.EDITOR_MCQS_ADD_OPTION_C_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_MCQ_OPT_C


async def mcq_receive_opt_c(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive option C, prompt for option D."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    context.user_data["mcq_opt_c"] = update.message.text.strip()

    await update.message.reply_text(
        text=t(Keys.EDITOR_MCQS_ADD_OPTION_D_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_MCQ_OPT_D


async def mcq_receive_opt_d(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive option D, prompt for correct answer."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    context.user_data["mcq_opt_d"] = update.message.text.strip()

    await update.message.reply_text(
        text=t(Keys.EDITOR_MCQS_ADD_ANSWER_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_MCQ_ANSWER


async def mcq_receive_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive correct answer, prompt for explanation."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    answer = update.message.text.strip().upper()
    if answer not in ("A", "B", "C", "D"):
        await update.message.reply_text(
            text="Please send A, B, C, or D.",
        )
        return EditorState.AWAIT_MCQ_ANSWER

    context.user_data["mcq_answer"] = answer

    await update.message.reply_text(
        text=t(Keys.EDITOR_MCQS_ADD_EXPLANATION_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_MCQ_EXPLANATION


async def mcq_receive_explanation(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive explanation, save MCQ and return to MCQs list."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["mcq_explanation"] = text if text.lower() != "skip" else None

    topic_id = context.user_data.get("editor_topic_id")

    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.topic_section_repository import TopicSectionRepository
            from src.services.mcq_service import MCQService

            # Get module_id from topic
            section_repo = TopicSectionRepository(session)
            topic = await section_repo.get_topic(topic_id)
            module_id = topic.module_id if topic else 1

            # Get internal user ID for created_by
            from src.repositories.admin_repository import AdminRepository
            admin_repo = AdminRepository(session)
            telegram_id = context.user_data.get("telegram_id", 0)
            admin_user = await admin_repo.get_user_by_telegram_id(telegram_id)
            created_by = admin_user.id if admin_user else 1

            mcq_svc = MCQService(session)
            mcq = await mcq_svc.add_mcq(
                module_id=module_id,
                question=context.user_data["mcq_question"],
                option_a=context.user_data["mcq_opt_a"],
                option_b=context.user_data["mcq_opt_b"],
                option_c=context.user_data["mcq_opt_c"],
                option_d=context.user_data["mcq_opt_d"],
                correct_answer=context.user_data["mcq_answer"],
                explanation=context.user_data.get("mcq_explanation"),
                created_by=created_by,
                topic_id=topic_id,
            )

        await update.message.reply_text(
            text=t(Keys.EDITOR_MCQS_ADDED, lang=lang, question=mcq.question[:50], answer=mcq.correct_answer),
        )

        return await _show_mcqs_list_reply(topic_id, update, context, lang)

    except Exception:
        logger.exception("Error saving MCQ for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def _show_mcqs_list_reply(topic_id: int, update, context, lang: str) -> int:
    """Show MCQs list as a reply (after adding)."""
    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.mcq_repository import MCQRepository
            mcq_repo = MCQRepository(session)
            mcqs = await mcq_repo.get_for_topic(topic_id)

        topic_title = context.user_data.get("editor_topic_title", "")
        text = t(Keys.EDITOR_MCQS_TITLE, lang=lang, title=topic_title, count=len(mcqs))
        lines: list[str] = []
        for i, mcq in enumerate(mcqs, 1):
            q_short = mcq.question[:50] + ("..." if len(mcq.question) > 50 else "")
            lines.append(f"Q{i}. {q_short} [{mcq.correct_answer}]")
        text += "\n\n" + "\n".join(lines)

        keyboard = get_mcqs_list_keyboard(topic_id, mcqs, lang=lang)
        await update.message.reply_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading MCQs for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def mcq_view(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.mcq.view:TOPIC_ID:MCQ_ID' — show MCQ detail."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.mcq.view:", "").split(":")
    topic_id = int(parts[0])
    mcq_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.mcq_repository import MCQRepository
            mcq_repo = MCQRepository(session)
            mcq = await mcq_repo.get_by_id(mcq_id)

        if not mcq:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return EditorState.SECTION_MENU

        explanation = mcq.explanation or "—"
        text = t(
            Keys.EDITOR_MCQS_DETAIL,
            lang=lang,
            index=1,
            question=mcq.question,
            option_a=mcq.option_a,
            option_b=mcq.option_b,
            option_c=mcq.option_c,
            option_d=mcq.option_d,
            answer=mcq.correct_answer,
            explanation=explanation,
        )
        keyboard = get_mcq_detail_keyboard(topic_id, mcq_id, lang=lang)
        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading MCQ %d", mcq_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def mcq_list_back(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.mcq.list:TOPIC_ID' — return to the MCQs list."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.mcq.list:", ""))

    return await _show_mcqs_list(topic_id, query, lang, context)


async def mcq_delete(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.mcq.del:TOPIC_ID:MCQ_ID' — ask for delete confirmation."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.mcq.del:", "").split(":")
    topic_id = int(parts[0])
    mcq_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.mcq_repository import MCQRepository
            mcq_repo = MCQRepository(session)
            mcq = await mcq_repo.get_by_id(mcq_id)

        if not mcq:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return EditorState.SECTION_MENU

        text = t(
            Keys.EDITOR_MCQS_DELETE_PROMPT,
            lang=lang,
            question=mcq.question[:100],
        )
        keyboard = get_mcq_confirm_keyboard(topic_id, mcq_id, lang=lang)
        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.MCQ_CONFIRM

    except Exception:
        logger.exception("Error preparing MCQ delete %d", mcq_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def mcq_delete_ok(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.mcq.del_ok:TOPIC_ID:MCQ_ID' — confirm and delete an MCQ."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.mcq.del_ok:", "").split(":")
    topic_id = int(parts[0])
    mcq_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            from src.services.mcq_service import MCQService
            mcq_svc = MCQService(session)
            await mcq_svc.unlink_from_topic(topic_id, mcq_id)
            await mcq_svc.remove_mcq(mcq_id)

        await query.answer(text=t(Keys.EDITOR_MCQS_DELETED, lang=lang), show_alert=True)
        return await _show_mcqs_list(topic_id, query, lang, context)

    except Exception:
        logger.exception("Error deleting MCQ %d", mcq_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ═══════════════════════════════════════════════════════════════════
# DRUG DETAIL MANAGEMENT (Drugs module only)
# ═══════════════════════════════════════════════════════════════════

def format_drug_detail_text(topic_title: str, detail) -> str:
    """Render a drug detail's medical text (single shared formatting path).

    Used by every Drug Detail display handler so that the same drug always
    renders identically regardless of how the detail screen is reached.
    """
    if not detail:
        return f"💊 **{topic_title}**\n\nNo drug details configured yet."
    lines: list[str] = []
    lines.append(f"💊 **{topic_title}**\n")
    lines.append(f"Generic: {detail.generic_name}")
    if detail.trade_names:
        lines.append(f"Trade: {detail.trade_names_display}")
    if detail.drug_class:
        lines.append(f"Class: {detail.drug_class}")
    if detail.route:
        lines.append(f"Route: {detail.route_display}")
    if detail.pregnancy_category:
        lines.append(f"Pregnancy: {detail.pregnancy_display}")
    if detail.controlled_drug:
        lines.append(f"Controlled: {detail.controlled_display}")
    return "\n".join(lines)


async def _show_drug_detail(topic_id: int, query, lang: str, context) -> int:
    """Show current drug detail for a topic."""
    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.drug_detail_repository import DrugDetailRepository
            drug_repo = DrugDetailRepository(session)
            detail = await drug_repo.get_by_topic_id(topic_id)

        topic_title = context.user_data.get("editor_topic_title", "")

        text = format_drug_detail_text(topic_title, detail)

        keyboard = get_drug_detail_keyboard(topic_id, detail is not None, lang=lang)
        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading drug detail for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def _prompt_drug_detail_edit(query, context, lang: str) -> int:
    """Show the first Drug Details wizard prompt for an edit session.

    Shared by the admin-panel entry (``editor.drug.edit``) and the reading-view
    direct-edit entry (``proto.edit:...:drug_detail``).
    """
    await query.edit_message_text(
        text=t(Keys.EDITOR_DRUG_GENERIC_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_DRUG_GENERIC


async def drug_edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.drug.edit:TOPIC_ID' — start drug detail wizard."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.drug.edit:", ""))
    context.user_data["editor_topic_id"] = topic_id

    return await _prompt_drug_detail_edit(query, context, lang)


async def drug_receive_generic(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive generic name, prompt for trade names."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    context.user_data["drug_generic"] = update.message.text.strip()

    await update.message.reply_text(
        text=t(Keys.EDITOR_DRUG_TRADE_NAMES_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_DRUG_TRADE


async def drug_receive_trade(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive trade names, prompt for drug class."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["drug_trade"] = text if text.lower() != "skip" else None

    await update.message.reply_text(
        text=t(Keys.EDITOR_DRUG_CLASS_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup([
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]),
    )
    return EditorState.AWAIT_DRUG_CLASS


async def drug_receive_class(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive drug class, prompt for route via keyboard."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["drug_class"] = text if text.lower() != "skip" else None

    # Show route selection keyboard
    from src.models.drug_detail import DRUG_ROUTES
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    rows: list[list[InlineKeyboardButton]] = []
    for route in DRUG_ROUTES:
        rows.append([
            InlineKeyboardButton(
                route["label"],
                callback_data=f"editor.drug.route:{route['key']}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            t(Keys.COMMON_SKIP, lang=lang) if hasattr(Keys, 'COMMON_SKIP') else "⏭ Skip",
            callback_data="editor.drug.route:skip",
        )
    ])
    rows.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data="back_to_menu",
        )
    ])

    await update.message.reply_text(
        text=t(Keys.EDITOR_DRUG_ROUTE_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return EditorState.AWAIT_DRUG_ROUTE


async def drug_receive_route(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive route, prompt for pregnancy category via keyboard."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["drug_route"] = text if text.lower() != "skip" else None

    # Show pregnancy category selection keyboard
    from src.models.drug_detail import PREGNANCY_CATEGORIES
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    rows: list[list[InlineKeyboardButton]] = []
    for cat in PREGNANCY_CATEGORIES:
        rows.append([
            InlineKeyboardButton(
                cat["label"],
                callback_data=f"editor.drug.preg:{cat['key']}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            "⏭ Skip",
            callback_data="editor.drug.preg:skip",
        )
    ])
    rows.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data="back_to_menu",
        )
    ])

    await update.message.reply_text(
        text=t(Keys.EDITOR_DRUG_PREGNANCY_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return EditorState.AWAIT_DRUG_PREGNANCY


async def drug_receive_pregnancy(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive pregnancy category, prompt for controlled drug via keyboard."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["drug_pregnancy"] = text.upper() if text.lower() != "skip" else None

    # Show controlled drug selection keyboard
    from src.models.drug_detail import CONTROLLED_SCHEDULES
    from telegram import InlineKeyboardButton, InlineKeyboardMarkup

    rows: list[list[InlineKeyboardButton]] = []
    for sched in CONTROLLED_SCHEDULES:
        rows.append([
            InlineKeyboardButton(
                sched["label"],
                callback_data=f"editor.drug.ctrl:{sched['key']}",
            )
        ])
    rows.append([
        InlineKeyboardButton(
            "⏭ Not controlled",
            callback_data="editor.drug.ctrl:skip",
        )
    ])
    rows.append([
        InlineKeyboardButton(
            t(Keys.COMMON_BACK, lang=lang),
            callback_data="back_to_menu",
        )
    ])

    await update.message.reply_text(
        text=t(Keys.EDITOR_DRUG_CONTROLLED_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return EditorState.AWAIT_DRUG_CONTROLLED


async def drug_receive_controlled(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Receive controlled drug, save and return to drug detail view."""
    if not update.message or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    text = update.message.text.strip()
    context.user_data["drug_controlled"] = text if text.lower() != "skip" else None

    topic_id = context.user_data.get("editor_topic_id")

    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.drug_detail_repository import DrugDetailRepository
            drug_repo = DrugDetailRepository(session)
            await drug_repo.upsert(
                topic_id=topic_id,
                generic_name=context.user_data["drug_generic"],
                trade_names=context.user_data.get("drug_trade"),
                drug_class=context.user_data.get("drug_class"),
                route=context.user_data.get("drug_route"),
                pregnancy_category=context.user_data.get("drug_pregnancy"),
                controlled_drug=context.user_data.get("drug_controlled"),
            )
            await session.commit()

        saved_text = t(
            Keys.EDITOR_DRUG_SAVED, lang=lang,
            generic=context.user_data["drug_generic"],
            drug_class=context.user_data.get("drug_class", "—"),
            route=context.user_data.get("drug_route", "—"),
        )

        # Admin came from the reading view → return there, not the admin editor.
        if context.user_data.pop("editor_from_proto", False):
            from src.handlers.proto import build_reading_view_data
            await update.message.reply_text(text=saved_text)
            view = await build_reading_view_data(topic_id, lang, is_admin=True)
            if view:
                view_text, view_keyboard = view
                await update.message.reply_text(
                    text=view_text, parse_mode="HTML", reply_markup=view_keyboard,
                )
            context.user_data.pop("editor_topic_id", None)
            context.user_data.pop("editor_topic_title", None)
            context.user_data.pop("editor_section_key", None)
            context.user_data.pop("editor_module_slug", None)
            return ConversationHandler.END

        await update.message.reply_text(text=saved_text)

        # Return to drug detail view
        return await _show_drug_detail_reply(topic_id, update, context, lang)

    except Exception:
        logger.exception("Error saving drug detail for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def drug_route_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.drug.route:KEY' — receive route from keyboard selection."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    route_key = query.data.replace("editor.drug.route:", "")
    context.user_data["drug_route"] = route_key if route_key != "skip" else None

    from src.models.drug_detail import PREGNANCY_CATEGORIES
    rows: list[list[InlineKeyboardButton]] = []
    for cat in PREGNANCY_CATEGORIES:
        rows.append([InlineKeyboardButton(cat["label"], callback_data=f"editor.drug.preg:{cat['key']}")])
    rows.append([InlineKeyboardButton("⏭ Skip", callback_data="editor.drug.preg:skip")])

    await query.edit_message_text(
        text=t(Keys.EDITOR_DRUG_PREGNANCY_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return EditorState.AWAIT_DRUG_PREGNANCY


async def drug_preg_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.drug.preg:KEY' — receive pregnancy category from keyboard."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    preg_key = query.data.replace("editor.drug.preg:", "")
    context.user_data["drug_pregnancy"] = preg_key if preg_key != "skip" else None

    from src.models.drug_detail import CONTROLLED_SCHEDULES
    rows: list[list[InlineKeyboardButton]] = []
    for sched in CONTROLLED_SCHEDULES:
        rows.append([InlineKeyboardButton(sched["label"], callback_data=f"editor.drug.ctrl:{sched['key']}")])
    rows.append([InlineKeyboardButton("⏭ Not controlled", callback_data="editor.drug.ctrl:skip")])

    await query.edit_message_text(
        text=t(Keys.EDITOR_DRUG_CONTROLLED_PROMPT, lang=lang),
        reply_markup=InlineKeyboardMarkup(rows),
    )
    return EditorState.AWAIT_DRUG_CONTROLLED


async def drug_ctrl_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.drug.ctrl:KEY' — receive controlled drug from keyboard, save."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END
    await query.answer()
    lang = _get_user_lang(context)
    ctrl_key = query.data.replace("editor.drug.ctrl:", "")
    context.user_data["drug_controlled"] = ctrl_key if ctrl_key != "skip" else None
    topic_id = context.user_data.get("editor_topic_id")

    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.drug_detail_repository import DrugDetailRepository
            drug_repo = DrugDetailRepository(session)
            trade_names = context.user_data.get("drug_trade")
            if trade_names and not trade_names.startswith("["):
                trade_names_list = [tn.strip() for tn in trade_names.split(",") if tn.strip()]
                import json
                trade_names = json.dumps(trade_names_list)
            await drug_repo.upsert(
                topic_id=topic_id,
                generic_name=context.user_data["drug_generic"],
                trade_names=trade_names,
                drug_class=context.user_data.get("drug_class"),
                route=context.user_data.get("drug_route"),
                pregnancy_category=context.user_data.get("drug_pregnancy"),
                controlled_drug=context.user_data.get("drug_controlled"),
            )
            await session.commit()

        saved_text = t(
            Keys.EDITOR_DRUG_SAVED, lang=lang,
            generic=context.user_data["drug_generic"],
            drug_class=context.user_data.get("drug_class", "—"),
            route=context.user_data.get("drug_route", "—"),
        )

        # Admin came from the reading view → return there, not the admin editor.
        if context.user_data.pop("editor_from_proto", False):
            from src.handlers.proto import build_reading_view_data
            await query.edit_message_text(text=saved_text)
            view = await build_reading_view_data(topic_id, lang, is_admin=True)
            if view:
                view_text, view_keyboard = view
                await context.bot.send_message(
                    chat_id=query.message.chat.id,
                    text=view_text, parse_mode="HTML", reply_markup=view_keyboard,
                )
            context.user_data.pop("editor_topic_id", None)
            context.user_data.pop("editor_topic_title", None)
            context.user_data.pop("editor_section_key", None)
            context.user_data.pop("editor_module_slug", None)
            return ConversationHandler.END

        await query.edit_message_text(text=saved_text)
        return await _show_drug_detail_reply_callback(topic_id, query, context, lang)

    except Exception:
        logger.exception("Error saving drug detail for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def _show_drug_detail_reply_callback(topic_id: int, query, context, lang: str) -> int:
    """Show drug detail as a callback reply (after keyboard-based save)."""
    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.drug_detail_repository import DrugDetailRepository
            drug_repo = DrugDetailRepository(session)
            detail = await drug_repo.get_by_topic_id(topic_id)

        topic_title = context.user_data.get("editor_topic_title", "")

        text = format_drug_detail_text(topic_title, detail)

        keyboard = get_drug_detail_keyboard(topic_id, detail is not None, lang=lang)
        await query.edit_message_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading drug detail for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def _show_drug_detail_reply(topic_id: int, update, context, lang: str) -> int:
    """Show drug detail as a reply (after saving)."""
    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.drug_detail_repository import DrugDetailRepository
            drug_repo = DrugDetailRepository(session)
            detail = await drug_repo.get_by_topic_id(topic_id)

        topic_title = context.user_data.get("editor_topic_title", "")

        text = format_drug_detail_text(topic_title, detail)

        keyboard = get_drug_detail_keyboard(topic_id, detail is not None, lang=lang)
        await update.message.reply_text(text=text, parse_mode="Markdown", reply_markup=keyboard)
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading drug detail for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Short Description (topic.description) ───────────────────────────

async def description_edit_start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.desc:TOPIC_ID' — show current short description and prompt."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("editor.desc:", ""))
    context.user_data["editor_topic_id"] = topic_id

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            topic = await service.get_topic(topic_id)

        if not topic:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return ConversationHandler.END

        if topic.description and topic.description.strip():
            display = t(
                Keys.EDITOR_DRUG_DESCRIPTION_CURRENT, lang=lang,
                description=topic.description,
            )
        else:
            display = t(Keys.EDITOR_DRUG_DESCRIPTION_EMPTY, lang=lang)

        prompt = t(Keys.EDITOR_DRUG_DESCRIPTION_PROMPT, lang=lang)

        await query.edit_message_text(
            text=f"{display}\n\n{prompt}",
            reply_markup=InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        t(Keys.COMMON_BACK, lang=lang),
                        callback_data="back_to_menu",
                    )
                ],
            ]),
        )
        return EditorState.AWAIT_DESCRIPTION

    except Exception:
        logger.exception("Error loading short description for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def description_receive(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle text message — save the short description and return to section menu."""
    if not update.message or not update.effective_user or not update.message.text:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    topic_id = context.user_data.get("editor_topic_id")
    if not topic_id:
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END

    try:
        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            await service.save_description(topic_id, update.message.text.strip())
            header, keyboard = await _build_section_menu_text_and_keyboard(
                service, topic_id, lang,
            )

        saved_label = t(Keys.EDITOR_DRUG_DESCRIPTION_SAVED, lang=lang)

        await update.message.reply_text(
            text=f"{saved_label}\n\n{header}",
            parse_mode="Markdown",
            reply_markup=keyboard,
        )
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error saving short description for topic %d", topic_id)
        await update.message.reply_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── ConversationHandler factory ────────────────────────────────────


async def proto_edit_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'proto.edit:<topic_id>:<section_key>' — jump to section editor from reading view."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    # Admin-only guard (defense in depth — the button is only shown to admins,
    # but verify here so a direct callback invocation cannot bypass it).
    from src.services.auth_service import is_admin
    if not await is_admin(query.from_user.id):
        return ConversationHandler.END

    parts = query.data.replace("proto.edit:", "").split(":", 1)
    if len(parts) != 2:
        return ConversationHandler.END

    try:
        topic_id = int(parts[0])
    except ValueError:
        return ConversationHandler.END
    section_key = parts[1]

    # Determine module_slug from the topic
    try:
        async with database_engine.async_session_factory() as session:
            from sqlalchemy import select as sa_select
            from sqlalchemy.orm import selectinload as sa_selectinload
            from src.models.topic import Topic

            result = await session.execute(
                sa_select(Topic)
                .where(Topic.id == topic_id)
                .options(sa_selectinload(Topic.module))
            )
            topic = result.scalar_one_or_none()
    except Exception:
        logger.exception("Error loading topic %d for proto edit", topic_id)
        return ConversationHandler.END

    if not topic or not topic.module:
        return ConversationHandler.END

    module_slug = topic.module.slug

    # Store editor context (same keys as the normal editor flow)
    context.user_data["editor_topic_id"] = topic_id
    context.user_data["editor_topic_title"] = topic.title
    context.user_data["editor_section_key"] = section_key
    context.user_data["editor_module_slug"] = module_slug
    context.user_data["editor_from_proto"] = True

    # Drug Details is a structured sidecar (DrugDetail model), not a text
    # TopicSection. Route it to the existing wizard instead of the text editor.
    if section_key == "drug_detail":
        if module_slug != "drugs":
            return ConversationHandler.END
        return await _prompt_drug_detail_edit(query, context, lang)

    # Load and display the section content (reuses the same logic as section_selected)
    try:
        from src.services.topic_editor_service import TopicEditorService
        from src.config.module_sections import get_section_title

        async with database_engine.async_session_factory() as session:
            service = TopicEditorService(session)
            raw_content = await service.get_section_content(topic_id, section_key)

        section_title = get_section_title(section_key, module_slug, lang)

        # Shared global text: current content (rendered via the global pipeline)
        # + the standard edit prompt (see src.handlers.content_editing).
        text = build_content_edit_prompt(title=section_title, stored=raw_content, lang=lang)

        # Jump into the existing Media Library for this topic
        buttons = [
            [InlineKeyboardButton(
                t(Keys.ADMIN_BTN_MEDIA, lang=lang),
                callback_data=f"editor.med.list:{topic_id}",
            )],
            [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
        ]

        await query.edit_message_text(
            text=text,
            parse_mode="HTML",
            reply_markup=InlineKeyboardMarkup(buttons),
        )
        return EditorState.AWAIT_CONTENT

    except Exception:
        logger.exception("Error opening proto edit for section '%s' topic %d", section_key, topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


# ── Section image management ──────────────────────────────────────


async def media_section_picker(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.sec:TOPIC_ID:MEDIA_ID' — show section picker for an image."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.sec:", "").split(":")
    if len(parts) != 2:
        return ConversationHandler.END

    try:
        topic_id = int(parts[0])
        media_id = int(parts[1])
    except ValueError:
        return ConversationHandler.END

    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.section_media_repository import SectionMediaRepository
            from src.repositories.topic_section_repository import TopicSectionRepository
            from src.config.module_sections import get_sections_for_module

            sm_repo = SectionMediaRepository(session)
            ts_repo = TopicSectionRepository(session)

            current_section_id = await sm_repo.get_section_for_media(media_id)

            topic = await ts_repo.get_topic(topic_id)
            module_slug = topic.module.slug if topic and topic.module else ""
            topic_sections = await ts_repo.get_sections(topic_id)
            id_by_key = {s.section_key: s.id for s in topic_sections}

            sections_def = get_sections_for_module(module_slug)
            sections_list = []
            for sec_def in sections_def:
                key = sec_def["key"]
                sec_id = id_by_key.get(key)
                if sec_id is not None:
                    title = t(sec_def["title_key"], lang=lang)
                    sections_list.append({"id": sec_id, "title": title})

        from src.keyboards.editor import get_section_assignment_keyboard
        keyboard = get_section_assignment_keyboard(
            topic_id, media_id, sections_list, current_section_id, lang=lang,
        )

        current_name = "None"
        for sec in sections_list:
            if sec["id"] == current_section_id:
                current_name = sec["title"]
                break

        await query.edit_message_text(
            text=f"📷 <b>Section Assignment</b>\n\nCurrent: {current_name}\n\nChoose a section:",
            parse_mode="HTML",
            reply_markup=keyboard,
        )
        return EditorState.SECTION_MENU

    except Exception:
        logger.exception("Error loading section picker for media %d", media_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


async def media_section_set(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'editor.med.sec_set:TOPIC_ID:MEDIA_ID:SECTION_ID_OR_NONE' — set section assignment."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("editor.med.sec_set:", "").split(":")
    if len(parts) != 3:
        return ConversationHandler.END

    try:
        topic_id = int(parts[0])
        media_id = int(parts[1])
    except ValueError:
        return ConversationHandler.END

    section_str = parts[2]
    section_id = None if section_str == "none" else int(section_str)

    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.section_media_repository import SectionMediaRepository
            sm_repo = SectionMediaRepository(session)
            await sm_repo.assign_to_section(section_id, media_id)
            await session.commit()

        return await _return_to_media_list_cb(topic_id, query, lang)

    except Exception:
        logger.exception("Error setting section for media %d", media_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
        return ConversationHandler.END


def build_editor_conversation_handler() -> ConversationHandler:
    """Create the ConversationHandler for the Topic Editor."""
    return ConversationHandler(
        entry_points=[
            CallbackQueryHandler(editor_entry, pattern=r"^editor\.list$"),
            CallbackQueryHandler(proto_edit_entry, pattern=r"^proto\.edit:"),
        ],
        states={
            EditorState.TOPIC_LIST: [
                CallbackQueryHandler(topic_selected, pattern=r"^editor:\d+$"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
                CallbackQueryHandler(editor_cancel, pattern=r"^admin\.area:content$"),
                CallbackQueryHandler(editor_cancel, pattern=r"^admin\.content$"),
            ],
            EditorState.SECTION_MENU: [
                CallbackQueryHandler(section_selected, pattern=r"^editor\.sec:"),
                CallbackQueryHandler(topic_selected, pattern=r"^editor:\d+$"),
                CallbackQueryHandler(save_draft, pattern=r"^editor\.save:"),
                CallbackQueryHandler(publish_topic, pattern=r"^editor\.pub:"),
                CallbackQueryHandler(unpublish_topic, pattern=r"^editor\.unpub:"),
                CallbackQueryHandler(delete_topic, pattern=r"^editor\.del:"),
                CallbackQueryHandler(preview_entry, pattern=r"^editor\.preview:"),
                CallbackQueryHandler(back_to_list, pattern=r"^editor\.list$"),
                # Media handlers
                CallbackQueryHandler(media_list_entry, pattern=r"^editor\.med\.list:"),
                CallbackQueryHandler(media_upload_request, pattern=r"^editor\.med\.upload:"),
                CallbackQueryHandler(media_set_cover, pattern=r"^editor\.med\.cover:"),
                CallbackQueryHandler(media_move_up, pattern=r"^editor\.med\.up:"),
                CallbackQueryHandler(media_move_down, pattern=r"^editor\.med\.down:"),
                CallbackQueryHandler(media_delete_request, pattern=r"^editor\.med\.del:"),
                CallbackQueryHandler(media_preview, pattern=r"^editor\.med\.preview:"),
                CallbackQueryHandler(media_reorder_start, pattern=r"^editor\.med\.reorder:"),
                CallbackQueryHandler(media_reorder_pick, pattern=r"^editor\.med\.pick:"),
                # Reference handlers
                CallbackQueryHandler(ref_add_start, pattern=r"^editor\.ref\.add:"),
                CallbackQueryHandler(ref_delete, pattern=r"^editor\.ref\.del:"),
                # MCQ handlers
                CallbackQueryHandler(mcq_add_start, pattern=r"^editor\.mcq\.add:"),
                CallbackQueryHandler(mcq_view, pattern=r"^editor\.mcq\.view:"),
                CallbackQueryHandler(mcq_delete, pattern=r"^editor\.mcq\.del:"),
                CallbackQueryHandler(mcq_list_back, pattern=r"^editor\.mcq\.list:"),
                # Drug detail handlers
                CallbackQueryHandler(drug_edit_start, pattern=r"^editor\.drug\.edit:"),
                CallbackQueryHandler(description_edit_start, pattern=r"^editor\.desc:"),
                # Section assignment handlers
                CallbackQueryHandler(media_section_picker, pattern=r"^editor\.med\.sec:"),
                CallbackQueryHandler(media_section_set, pattern=r"^editor\.med\.sec_set:"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_CONTENT: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, receive_content),
                CallbackQueryHandler(media_list_entry, pattern=r"^editor\.med\.list:"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAITING_MEDIA: [
                MessageHandler(filters.PHOTO | filters.VIDEO | filters.Document.ALL, media_receive_file),
                CallbackQueryHandler(media_list_entry, pattern=r"^editor\.med\.list:"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.PREVIEW: [
                CallbackQueryHandler(topic_selected, pattern=r"^editor:\d+$"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.DELETE_CONFIRM: [
                CallbackQueryHandler(delete_confirmed, pattern=r"^editor\.del_ok:"),
                CallbackQueryHandler(media_remove_from_topic, pattern=r"^editor\.med\.remove:"),
                CallbackQueryHandler(media_purge_permanently, pattern=r"^editor\.med\.purge:"),
                CallbackQueryHandler(media_purge_confirmed, pattern=r"^editor\.med\.purge_ok:"),
                CallbackQueryHandler(media_list_entry, pattern=r"^editor\.med\.list:"),
                CallbackQueryHandler(topic_selected, pattern=r"^editor:\d+$"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.MCQ_CONFIRM: [
                CallbackQueryHandler(mcq_delete_ok, pattern=r"^editor\.mcq\.del_ok:"),
                CallbackQueryHandler(mcq_list_back, pattern=r"^editor\.mcq\.list:"),
                CallbackQueryHandler(topic_selected, pattern=r"^editor:\d+$"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            # Reference add wizard states
            EditorState.AWAIT_REF_TITLE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ref_receive_title),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_REF_TYPE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ref_receive_type),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_REF_AUTHORS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ref_receive_authors),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_REF_JOURNAL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ref_receive_journal),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_REF_YEAR: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ref_receive_year),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_REF_DOI: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ref_receive_doi),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_REF_URL: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, ref_receive_url),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            # MCQ add wizard states
            EditorState.AWAIT_MCQ_QUESTION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, mcq_receive_question),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_MCQ_OPT_A: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, mcq_receive_opt_a),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_MCQ_OPT_B: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, mcq_receive_opt_b),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_MCQ_OPT_C: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, mcq_receive_opt_c),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_MCQ_OPT_D: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, mcq_receive_opt_d),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_MCQ_ANSWER: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, mcq_receive_answer),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_MCQ_EXPLANATION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, mcq_receive_explanation),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            # Drug detail wizard states
            EditorState.AWAIT_DRUG_GENERIC: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, drug_receive_generic),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_DRUG_TRADE: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, drug_receive_trade),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_DRUG_CLASS: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, drug_receive_class),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_DRUG_ROUTE: [
                CallbackQueryHandler(drug_route_callback, pattern=r"^editor\.drug\.route:"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_DRUG_PREGNANCY: [
                CallbackQueryHandler(drug_preg_callback, pattern=r"^editor\.drug\.preg:"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_DRUG_CONTROLLED: [
                CallbackQueryHandler(drug_ctrl_callback, pattern=r"^editor\.drug\.ctrl:"),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
            EditorState.AWAIT_DESCRIPTION: [
                MessageHandler(filters.TEXT & ~filters.COMMAND, description_receive),
                CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", editor_cancel),
            CallbackQueryHandler(editor_cancel, pattern=r"^back_to_menu$"),
            CallbackQueryHandler(editor_cancel, pattern=r"^admin\.area:content$"),
            CallbackQueryHandler(editor_cancel, pattern=r"^admin\.content$"),
        ],
        per_message=False,
    )
