"""Topic Viewer handler for Takhedrology bot.

Read-only viewer that displays topic content with dynamically loaded sections.
Uses the same module_sections.py registry as the Topic Editor — no duplication.

Flow:
  topic:<id> → load topic + module → load sections from registry → format + display
  viewer.gallery:<id> → show image collection
  viewer.videos:<id> → show video collection
  viewer.docs:<id> → show document collection
  viewer.open:<id>:<media_id> → send media file to chat
  viewer.refs:<id> → show references list
  viewer.mcq:<id> → start MCQ quiz
  viewer.mcq_ans:<topic_id>:<mcq_id>:<answer> → answer an MCQ
  viewer.mcq_next:<topic_id> → next MCQ question
"""

from __future__ import annotations

import logging
import os

from sqlalchemy import select
from sqlalchemy.orm import selectinload
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup, InputMediaPhoto
from telegram.ext import ContextTypes

from src.config.module_sections import SectionDef, get_sections_for_module
from src.config.settings import settings
import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.keyboards.module import (
    get_topic_viewer_keyboard,
    get_viewer_media_keyboard,
)
from src.models.module import Module
from src.models.topic import Topic
from src.models.topic_section import TopicSection
from src.repositories.media_repository import MediaRepository
from src.repositories.reference_repository import ReferenceRepository
from src.repositories.mcq_repository import MCQRepository
from src.repositories.drug_detail_repository import DrugDetailRepository
from src.services.media_service import MediaService, resolve_image_input
from src.services.reference_service import ReferenceService
from src.services.mcq_service import MCQService
from src.utils.messaging import edit_or_resend_text
from src.utils.content import render_stored_content
from src.utils.text_formatter import TextFormatter

logger = logging.getLogger(__name__)

_MAX_MESSAGE_LENGTH = 4096

# Sections that show placeholder instead of inline content
_PLACEHOLDER_SECTIONS: set[str] = set()


def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("language_code", "en")


def _format_drug_quick_facts(detail, lang: str) -> str:
    """Format DrugDetail structured data as Quick Facts section (HTML).

    Values are user-derived, so they are HTML-escaped. Field labels are
    static UI chrome and use plain <b> tags; they are not run through the
    TextFormatter because they are metadata, not descriptive content.
    """
    lines: list[str] = []
    if detail.drug_class:
        lines.append(f"<b>Drug Class:</b> {TextFormatter.escape(detail.drug_class)}")
    if detail.pregnancy_category:
        value = TextFormatter.escape(detail.pregnancy_category)
        lines.append(f"<b>Pregnancy Category:</b> {value}")
    if detail.controlled_drug:
        value = TextFormatter.escape(detail.controlled_drug)
        lines.append(f"<b>Controlled Drug:</b> Schedule {value}")
    if detail.route:
        lines.append(f"<b>Route:</b> {TextFormatter.escape(detail.route)}")
    return "\n".join(lines)


def _format_topic_message(
    topic: Topic,
    module_slug: str,
    sections_data: dict[str, str],
    lang: str,
    drug_detail=None,
    references: list | None = None,
    mcq_count: int = 0,
) -> str:
    """Build the full topic display message from section data.

    Only includes sections that have content. Empty sections are hidden.
    Media is shown as category buttons, not inline.

    Rendered as Telegram HTML: static UI labels use <b>/<i> tags directly,
    while all user-derived content (titles, descriptions, section bodies,
    quick-fact values, references) is escaped and — for descriptive content —
    passed through ``TextFormatter.format_section``. The section body is the
    only part that goes through the full formatter; metadata stays escaped
    but unformatted.
    """
    from src.config.module_sections import get_section_title

    icon = topic.module.icon or "📖"
    title_html = f"<b>{TextFormatter.escape(topic.title)}</b>"
    parts: list[str] = []

    # ── Drug-specific header ──────────────────────────────────────
    if module_slug == "drugs" and drug_detail:
        parts.append(f"{icon} {title_html}")
        if drug_detail.generic_name:
            parts.append(f"<i>Generic:</i> {TextFormatter.escape(drug_detail.generic_name)}")
        if drug_detail.trade_names:
            parts.append(f"<i>Trade:</i> {TextFormatter.escape(drug_detail.trade_names)}")
    else:
        parts.append(f"{icon} {title_html}")

    if topic.description:
        parts.append(f"\n{TextFormatter.format_section(topic.description, _lang=lang)}")

    parts.append(f"\n{'━' * 24}")

    # ── Drug Quick Facts (drugs module only) ──────────────────────
    if module_slug == "drugs" and drug_detail:
        quick_facts = _format_drug_quick_facts(drug_detail, lang)
        if quick_facts:
            parts.append(f"\n<b>Quick Facts</b>\n{quick_facts}")

    # ── Content sections ──────────────────────────────────────────
    sections_def = get_sections_for_module(module_slug)
    for section in sections_def:
        key = section["key"]
        if key in _PLACEHOLDER_SECTIONS:
            continue
        if key in sections_data and sections_data[key]:
            title = get_section_title(key, module_slug, lang)
            content = sections_data[key]
            parts.append(f"\n<b>{TextFormatter.escape(title)}</b>\n{content}")

    # ── References (numbered) ─────────────────────────────────────
    if references:
        parts.append("\n" + t(Keys.VIEWER_REFERENCES_TITLE, lang=lang, count=len(references)))
        ref_svc = ReferenceService.__new__(ReferenceService)
        for i, ref in enumerate(references, 1):
            parts.append(TextFormatter.escape(ref_svc.format_reference(ref, i)))

    text = "\n".join(parts)

    if len(text) > _MAX_MESSAGE_LENGTH:
        text = text[: _MAX_MESSAGE_LENGTH - 20] + "\n\n..."

    return text


# ── Topic detail ───────────────────────────────────────────────────

async def topic_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'topic:<id>' — show topic with dynamic section viewer."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)

    try:
        topic_id = int(query.data.replace("topic:", ""))
    except ValueError:
        await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
        return

    try:
        async with database_engine.async_session_factory() as session:
            # Load topic with module eagerly
            result = await session.execute(
                select(Topic)
                .where(Topic.id == topic_id)
                .options(selectinload(Topic.module))
            )
            topic = result.scalar_one_or_none()

            if not topic:
                await query.edit_message_text(
                    text=t(Keys.ERROR_NOT_FOUND, lang=lang),
                )
                return

            module_slug = topic.module.slug
            module_icon = topic.module.icon or "📖"

            # Medical-card drug viewer (all drugs-module topics)
            if module_slug == "drugs":
                from src.handlers.proto import show_proto_overview

                await show_proto_overview(query, context, topic, lang)
                return

            # Load all sections for this topic
            result = await session.execute(
                select(TopicSection)
                .where(TopicSection.topic_id == topic_id)
                .order_by(TopicSection.id)
            )
            sections = result.scalars().all()

            # Load media
            media_repo = MediaRepository(session)
            media_links = await media_repo.get_media_for_topic_with_links(topic_id)

            # Load references
            ref_repo = ReferenceRepository(session)
            references = await ref_repo.get_for_topic(topic_id)

            # Load MCQ count
            mcq_repo = MCQRepository(session)
            mcq_count = await mcq_repo.count_for_topic(topic_id)

            # Load drug detail (drugs module only)
            drug_detail = None
            if module_slug == "drugs":
                drug_repo = DrugDetailRepository(session)
                drug_detail = await drug_repo.get_by_topic_id(topic_id)

        # Build sections data dict (only non-empty)
        # Build sections data dict (only non-empty)
        sections_data: dict[str, str] = {}
        for s in sections:
            if s.section_data and s.section_data.strip():
                # Render HTML with entities for display via the global content system.
                sections_data[s.section_key] = render_stored_content(s.section_data)

        # Categorize media
        media_svc = MediaService(media_repo)
        categories = media_svc.categorize_media(media_links)

        media_counts = {
            "images": len(categories["images"]),
            "videos": len(categories["videos"]),
            "documents": len(categories["documents"]),
        }
        has_media = any(c > 0 for c in media_counts.values())

        # Format the message
        text = _format_topic_message(
            topic, module_slug, sections_data, lang,
            drug_detail=drug_detail,
            references=references,
            mcq_count=mcq_count,
        )

        # Add media summary to text if media exists
        if has_media:
            summary_parts: list[str] = []
            if media_counts["images"] > 0:
                summary_parts.append(
                    t(Keys.VIEWER_GALLERY, lang=lang, count=media_counts["images"])
                )
            if media_counts["videos"] > 0:
                summary_parts.append(
                    t(Keys.VIEWER_VIDEOS, lang=lang, count=media_counts["videos"])
                )
            if media_counts["documents"] > 0:
                summary_parts.append(
                    t(Keys.VIEWER_DOCUMENTS, lang=lang, count=media_counts["documents"])
                )
            text += t(Keys.VIEWER_MEDIA_HEADING, lang=lang, items=' · '.join(summary_parts))

        # Add MCQ summary
        if mcq_count > 0:
            text += t(Keys.VIEWER_MCQ_SUMMARY, lang=lang, count=mcq_count)

        # Check for cover image
        cover_media = None
        for item in media_links:
            if item["is_cover"]:
                cover_media = item["media"]
                break

        # Build keyboard
        keyboard = get_topic_viewer_keyboard(
            topic_id=topic_id,
            module_slug=module_slug,
            media_counts=media_counts if has_media else None,
            ref_count=len(references),
            mcq_count=mcq_count,
            lang=lang,
        )

        # If there's a cover image, send as photo + text
        kind, value = resolve_image_input(cover_media) if cover_media else ("none", None)
        if kind != "none":
            try:
                await query.message.delete()

                if kind == "file_id":
                    await context.bot.send_photo(
                        chat_id=query.message.chat_id,
                        photo=value,
                        caption=text[:1024] if len(text) <= 1024 else None,
                        parse_mode="HTML",
                        reply_markup=keyboard if len(text) <= 1024 else None,
                    )
                else:
                    with open(value, "rb") as photo_file:
                        await context.bot.send_photo(
                            chat_id=query.message.chat_id,
                            photo=photo_file,
                            caption=text[:1024] if len(text) <= 1024 else None,
                            parse_mode="HTML",
                            reply_markup=keyboard if len(text) <= 1024 else None,
                        )

                if len(text) > 1024:
                    await context.bot.send_message(
                        chat_id=query.message.chat_id,
                        text=text,
                        parse_mode="HTML",
                        reply_markup=keyboard,
                    )
                return
            except Exception:
                logger.warning("Failed to send cover photo, falling back to text")

        # No cover image or fallback — send as text
        await query.edit_message_text(
            text=text,
            parse_mode="HTML",
            reply_markup=keyboard,
        )

    except Exception:
        logger.exception("Error loading topic %d for viewer", topic_id)
        await query.edit_message_text(
            text=t(Keys.ERROR_GENERAL, lang=lang),
            reply_markup=InlineKeyboardMarkup([
                [InlineKeyboardButton(t(Keys.COMMON_BACK, lang=lang), callback_data="back_to_menu")],
            ]),
        )


# ── References viewer ─────────────────────────────────────────────

async def references_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'viewer.refs:<id>' — show references list."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("viewer.refs:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            ref_repo = ReferenceRepository(session)
            references = await ref_repo.get_for_topic(topic_id)

            # Get topic title
            result = await session.execute(
                select(Topic).where(Topic.id == topic_id)
            )
            topic = result.scalar_one_or_none()
            topic_title = topic.title if topic else ""

        if not references:
            await edit_or_resend_text(
                query,
                context,
                t(Keys.VIEWER_REFERENCES_EMPTY, lang=lang),
                parse_mode="Markdown",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton(
                        t(Keys.COMMON_BACK, lang=lang),
                        callback_data=f"topic:{topic_id}",
                    )
                ]]),
            )
            return

        ref_svc = ReferenceService.__new__(ReferenceService)
        lines: list[str] = []
        lines.append(t(Keys.VIEWER_REFERENCES_TITLE, lang=lang, count=len(references)))
        lines.append(f"📖 **{topic_title}**\n")
        for i, ref in enumerate(references, 1):
            lines.append(ref_svc.format_reference(ref, i))

        text = "\n\n".join(lines)

        if len(text) > _MAX_MESSAGE_LENGTH:
            text = text[:_MAX_MESSAGE_LENGTH - 20] + "\n\n..."

        # Build keyboard with DOI/URL buttons per reference
        keyboard_rows: list[list[InlineKeyboardButton]] = []
        for i, ref in enumerate(references, 1):
            buttons: list[InlineKeyboardButton] = []
            if ref.doi:
                buttons.append(InlineKeyboardButton(
                    f"[{i}] DOI",
                    url=f"https://doi.org/{ref.doi}",
                ))
            if ref.url:
                buttons.append(InlineKeyboardButton(
                    t(Keys.VIEWER_REF_OPEN, lang=lang, i=i),
                    url=ref.url,
                ))
            if buttons:
                keyboard_rows.append(buttons)

        keyboard_rows.append([
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=f"topic:{topic_id}",
            )
        ])

        await edit_or_resend_text(
            query,
            context,
            text,
            parse_mode="Markdown",
            reply_markup=InlineKeyboardMarkup(keyboard_rows),
        )

    except Exception:
        logger.exception("Error showing references for topic %d", topic_id)
        await edit_or_resend_text(
            query,
            context,
            t(Keys.ERROR_GENERAL, lang=lang),
            parse_mode="Markdown",
        )


# ── MCQ Quiz ──────────────────────────────────────────────────────

async def mcq_quiz_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'viewer.mcq:<id>' — start MCQ quiz for a topic."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("viewer.mcq:", ""))

    try:
        async with database_engine.async_session_factory() as session:
            mcq_repo = MCQRepository(session)
            mcqs = await mcq_repo.get_for_topic(topic_id)

            result = await session.execute(
                select(Topic).where(Topic.id == topic_id)
            )
            topic = result.scalar_one_or_none()
            topic_title = topic.title if topic else ""

        if not mcqs:
            await query.edit_message_text(
                text=t(Keys.VIEWER_MCQ_NO_QUESTIONS, lang=lang),
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton(
                        t(Keys.COMMON_BACK, lang=lang),
                        callback_data=f"topic:{topic_id}",
                    )
                ]]),
            )
            return

        # Store quiz state in context
        import random
        shuffled = mcqs[:]
        random.shuffle(shuffled)

        context.user_data["mcq_quiz"] = {
            "topic_id": topic_id,
            "topic_title": topic_title,
            "questions": [q.id for q in shuffled],
            "current_index": 0,
            "correct_count": 0,
            "total": len(shuffled),
        }

        # Show first question
        await _show_mcq_question(query, context, lang)

    except Exception:
        logger.exception("Error starting MCQ quiz for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))


async def _show_mcq_question(query, context, lang: str) -> None:
    """Display the current MCQ question in the quiz."""
    quiz = context.user_data.get("mcq_quiz")
    if not quiz:
        return

    idx = quiz["current_index"]
    if idx >= quiz["total"]:
        # Quiz finished
        await _finish_quiz(query, context, lang)
        return

    mcq_id = quiz["questions"][idx]

    async with database_engine.async_session_factory() as session:
        mcq_repo = MCQRepository(session)
        mcq = await mcq_repo.get_by_id(mcq_id)

    if not mcq:
        quiz["current_index"] += 1
        await _show_mcq_question(query, context, lang)
        return

    mcq_svc = MCQService.__new__(MCQService)
    text = mcq_svc.format_mcq_question(mcq, idx + 1)
    text += f"\n\n📊 {quiz['correct_count']}/{idx} correct so far"

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"A) {mcq.option_a[:30]}", callback_data=f"viewer.mcq_ans:{quiz['topic_id']}:{mcq_id}:A"),
            InlineKeyboardButton(f"B) {mcq.option_b[:30]}", callback_data=f"viewer.mcq_ans:{quiz['topic_id']}:{mcq_id}:B"),
        ],
        [
            InlineKeyboardButton(f"C) {mcq.option_c[:30]}", callback_data=f"viewer.mcq_ans:{quiz['topic_id']}:{mcq_id}:C"),
            InlineKeyboardButton(f"D) {mcq.option_d[:30]}", callback_data=f"viewer.mcq_ans:{quiz['topic_id']}:{mcq_id}:D"),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=f"topic:{quiz['topic_id']}",
            ),
        ],
    ])

    await query.edit_message_text(
        text=text,
        parse_mode="Markdown",
        reply_markup=keyboard,
    )


async def mcq_answer_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'viewer.mcq_ans:<topic_id>:<mcq_id>:<answer>' — process MCQ answer."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("viewer.mcq_ans:", "").split(":")
    topic_id = int(parts[0])
    mcq_id = int(parts[1])
    user_answer = parts[2]

    quiz = context.user_data.get("mcq_quiz")
    if not quiz or quiz["topic_id"] != topic_id:
        return

    try:
        async with database_engine.async_session_factory() as session:
            mcq_repo = MCQRepository(session)
            mcq = await mcq_repo.get_by_id(mcq_id)

        if not mcq:
            return

        is_correct = mcq.correct_answer.upper() == user_answer.upper()
        if is_correct:
            quiz["correct_count"] += 1

        mcq_svc = MCQService.__new__(MCQService)
        result_text = mcq_svc.format_mcq_result(mcq, user_answer, is_correct)

        # Show result with next button
        quiz["current_index"] += 1
        idx = quiz["current_index"]

        if idx >= quiz["total"]:
            # Last question — show finish
            result_text += f"\n\n📊 **Score: {quiz['correct_count']}/{quiz['total']}**"
            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        t(Keys.VIEWER_MCQ_FINISH, lang=lang),
                        callback_data=f"viewer.mcq_score:{topic_id}",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        t(Keys.COMMON_BACK, lang=lang),
                        callback_data=f"topic:{topic_id}",
                    ),
                ],
            ])
        else:
            keyboard = InlineKeyboardMarkup([
                [
                    InlineKeyboardButton(
                        f"➡ Next ({idx + 1}/{quiz['total']})",
                        callback_data=f"viewer.mcq_next:{topic_id}",
                    ),
                ],
                [
                    InlineKeyboardButton(
                        t(Keys.COMMON_BACK, lang=lang),
                        callback_data=f"topic:{topic_id}",
                    ),
                ],
            ])

        await query.edit_message_text(
            text=result_text,
            parse_mode="Markdown",
            reply_markup=keyboard,
        )

    except Exception:
        logger.exception("Error processing MCQ answer")
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))


async def mcq_next_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'viewer.mcq_next:<topic_id>' — show next MCQ question."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)

    quiz = context.user_data.get("mcq_quiz")
    if not quiz:
        return

    await _show_mcq_question(query, context, lang)


async def mcq_score_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'viewer.mcq_score:<topic_id>' — show final quiz score and record progress."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)

    quiz = context.user_data.get("mcq_quiz")
    if not quiz:
        return

    topic_id = int(query.data.replace("viewer.mcq_score:", ""))
    correct = quiz["correct_count"]
    total = quiz["total"]
    pct = round(correct / total * 100) if total > 0 else 0

    # Record quiz progress
    try:
        async with database_engine.async_session_factory() as session:
            from src.repositories.admin_repository import AdminRepository
            from src.repositories.quiz_progress_repository import QuizProgressRepository

            admin_repo = AdminRepository(session)
            telegram_id = query.from_user.id
            admin_user = await admin_repo.get_user_by_telegram_id(telegram_id)

            if admin_user:
                progress_repo = QuizProgressRepository(session)
                await progress_repo.record_attempt(
                    user_id=admin_user.id,
                    topic_id=topic_id,
                    score=correct,
                    total=total,
                )
                await session.commit()
    except Exception:
        logger.exception("Error recording quiz progress for user %d", query.from_user.id)

    text = t(Keys.VIEWER_MCQ_SCORE, lang=lang, correct=correct, total=total, percentage=pct)

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "🔄 Try Again",
                callback_data=f"viewer.mcq:{topic_id}",
            ),
        ],
        [
            InlineKeyboardButton(
                t(Keys.COMMON_BACK, lang=lang),
                callback_data=f"topic:{topic_id}",
            ),
        ],
    ])

    # Clear quiz state
    context.user_data.pop("mcq_quiz", None)

    await query.edit_message_text(
        text=text,
        parse_mode="Markdown",
        reply_markup=keyboard,
    )


# ── Media collection viewers ──────────────────────────────────────

async def _show_media_collection(
    query,
    topic_id: int,
    category: str,
    lang: str,
) -> None:
    """Show a media collection (gallery, videos, documents)."""
    module_slug = ""

    try:
        async with database_engine.async_session_factory() as session:
            result = await session.execute(
                select(Topic)
                .where(Topic.id == topic_id)
                .options(selectinload(Topic.module))
            )
            topic = result.scalar_one_or_none()
            if topic:
                module_slug = topic.module.slug

            media_repo = MediaRepository(session)
            media_links = await media_repo.get_media_for_topic_with_links(topic_id)

        media_svc = MediaService(media_repo)
        categories = media_svc.categorize_media(media_links)

        items = categories.get(category, [])

        if not items:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return

        label_key = {
            "images": Keys.VIEWER_GALLERY,
            "videos": Keys.VIEWER_VIDEOS,
            "documents": Keys.VIEWER_DOCUMENTS,
        }.get(category, Keys.VIEWER_GALLERY)

        title = t(label_key, lang=lang, count=len(items))

        keyboard = get_viewer_media_keyboard(
            topic_id, items, category, module_slug, lang=lang,
        )

        await query.edit_message_text(
            text=title,
            reply_markup=keyboard,
        )

    except Exception:
        logger.exception("Error showing media collection for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))


async def gallery_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle image gallery callbacks — swipe-only carousel (media group).

    Supports both topic stores:
      * ``viewer.gallery:<id>`` → standard module topic (``topic_media``)
      * ``tree.gal:<id>``       → content-tree topic (``content_node_media``)

    The gallery is delivered as a native Telegram media group, giving the
    user horizontal touch-swipe navigation and position dots — no arrows.
    """
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)

    if query.data.startswith("tree.gal:"):
        topic_id = int(query.data.replace("tree.gal:", ""))
        await _send_gallery_carousel(query, context, topic_id, lang, kind="tree")
    else:
        topic_id = int(query.data.replace("viewer.gallery:", ""))
        await _send_gallery_carousel(query, context, topic_id, lang)


async def _send_gallery_carousel(
    query,
    context,
    topic_id: int,
    lang: str,
    *,
    kind: str = "topic",
) -> None:
    """Send a topic's gallery images as a swipeable media group.

    ``kind`` selects which media junction the topic uses:
      * ``"topic"`` → ``topic_media`` (standard modules: Drugs, etc.)
      * ``"tree"``  → ``content_node_media`` (content-tree topics)
    """
    try:
        async with database_engine.async_session_factory() as session:
            if kind == "tree":
                from src.repositories.content_node_repository import ContentNodeRepository

                media_items = await ContentNodeRepository(session).get_media_for_topic(topic_id)
            else:
                media_repo = MediaRepository(session)
                svc = MediaService(media_repo)
                links = await svc.get_topic_media(topic_id)
                # Prefer curated gallery placement, else fall back to all images.
                gallery = [l for l in links if l["placement"] == "gallery" and l["media"].is_image]
                if not gallery:
                    gallery = [l for l in links if l["media"].is_image]
                media_items = [l["media"] for l in gallery]

        media_items = [m for m in media_items if getattr(m, "is_image", False)]
        if not media_items:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return

        inputs: list[InputMediaPhoto] = []
        for m in media_items[:10]:
            input_kind, value = resolve_image_input(m)
            caption = (m.title or m.file_name or "").strip()
            if input_kind == "file_id":
                inputs.append(InputMediaPhoto(media=value, caption=caption))
            elif input_kind == "path":
                with open(value, "rb") as f:
                    inputs.append(InputMediaPhoto(media=f, caption=caption))

        if not inputs:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return

        chat_id = query.message.chat.id

        if len(inputs) == 1:
            await context.bot.send_photo(
                chat_id=chat_id,
                photo=inputs[0].media,
                caption=inputs[0].caption,
            )
        else:
            await context.bot.send_media_group(
                chat_id=chat_id,
                media=inputs,
            )
    except Exception:
        logger.exception("Error sending gallery carousel for topic %d", topic_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))


async def videos_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'viewer.videos:<id>' — show video collection."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("viewer.videos:", ""))
    await _show_media_collection(query, topic_id, "videos", lang)


async def docs_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'viewer.docs:<id>' — show document collection."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)
    topic_id = int(query.data.replace("viewer.docs:", ""))
    await _show_media_collection(query, topic_id, "documents", lang)


async def open_media_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Handle 'viewer.open:<topic_id>:<media_id>' — send media file to chat."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("viewer.open:", "").split(":")
    topic_id = int(parts[0])
    media_id = int(parts[1])

    try:
        async with database_engine.async_session_factory() as session:
            media_repo = MediaRepository(session)
            media = await media_repo.get_media_by_id(media_id)

        if not media or not media.storage_path:
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return

        file_path = os.path.join(settings.media_upload_dir, media.storage_path)

        if not os.path.exists(file_path):
            await query.edit_message_text(text=t(Keys.ERROR_NOT_FOUND, lang=lang))
            return

        name = media.original_filename or media.file_name or media.title

        if media.is_image:
            kind, value = resolve_image_input(media)
            if kind == "file_id":
                await context.bot.send_photo(
                    chat_id=query.message.chat_id,
                    photo=value,
                    caption=name,
                )
                return
            # Fall back to the local file (which is verified to exist above).

        with open(file_path, "rb") as f:
            if media.is_image:
                await context.bot.send_photo(
                    chat_id=query.message.chat_id,
                    photo=f,
                    caption=name,
                )
            elif media.is_video:
                await context.bot.send_video(
                    chat_id=query.message.chat_id,
                    video=f,
                    caption=name,
                )
            elif media.is_pdf:
                await context.bot.send_document(
                    chat_id=query.message.chat_id,
                    document=f,
                    caption=name,
                )
            elif media.is_audio:
                await context.bot.send_audio(
                    chat_id=query.message.chat_id,
                    audio=f,
                    caption=name,
                )
            else:
                await context.bot.send_document(
                    chat_id=query.message.chat_id,
                    document=f,
                    caption=name,
                )

    except Exception:
        logger.exception("Error opening media %d", media_id)
        await query.edit_message_text(text=t(Keys.ERROR_GENERAL, lang=lang))
