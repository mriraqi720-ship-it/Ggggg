# Tests for Telegram MessageEntity storage and rendering
import pytest
import os

# These tests verify that the entity payload is stored as JSON (when present)
# and that the rendering pipeline correctly converts the stored entities
# into HTML without ever exposing the JSON literal to the user.

import json
from telegram import MessageEntity

from src.services.topic_editor_service import TopicEditorService
from src.utils.entity_utils import decode_section_content, apply_entities_to_html
from tests.test_functional import _test_session_factory, make_user, make_message, make_update, make_context, setup_db

# Fixtures from test_functional are available (e.g., _test_session_factory, make_user, make_message, make_update, make_context)

async def test_store_and_render_entities():
    """Save a section with bold, underline and blockquote entities and verify HTML output."""
    await setup_db()
    async with _test_session_factory() as session:
        # Create minimal topic and module
        from src.models.module import Module
        from src.models.content_status import ContentStatus
        from src.models.user import User
        from src.models.topic import Topic
        from sqlalchemy import select

        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one_or_none()
        status = (await session.execute(select(ContentStatus).where(ContentStatus.name == "draft"))).scalar_one_or_none()
        user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one_or_none()

        topic = Topic(module_id=mod.id, slug="ent-test", title="Entity Test", description="", status_id=status.id, created_by=user.id)
        session.add(topic)
        await session.flush()
        topic_id = topic.id

        # Prepare text and entities (ASCII -> offsets match UTF‑16)
        text = "Bold underline blockquote"
        entities = [
            MessageEntity(type='bold', offset=0, length=4),          # "Bold"
            MessageEntity(type='underline', offset=5, length=9),    # "underline"
            MessageEntity(type='blockquote', offset=15, length=10), # "blockquote"
        ]

        service = TopicEditorService(session)
        await service.save_section(topic_id, "test_section", text, entities)
        # Verify raw storage is JSON
        raw = await service.get_section_content(topic_id, "test_section")
        data = json.loads(raw)
        assert data["text"] == text
        assert isinstance(data["entities"], list)
        # Decode & render
        decoded_text, decoded_entities = decode_section_content(raw)
        rendered = apply_entities_to_html(decoded_text, decoded_entities)
        assert "<b>Bold</b>" in rendered
        assert "<u>underline</u>" in rendered
        assert "<blockquote>blockquote</blockquote>" in rendered
        # Ensure no JSON fragments appear
        assert "{\"text\"" not in rendered

async def test_plain_text_unchanged():
    """Old plain‑text sections must render unchanged."""
    await setup_db()
    async with _test_session_factory() as session:
        from src.models.module import Module
        from src.models.content_status import ContentStatus
        from src.models.user import User
        from src.models.topic import Topic
        from sqlalchemy import select
        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one_or_none()
        status = (await session.execute(select(ContentStatus).where(ContentStatus.name == "draft"))).scalar_one_or_none()
        user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one_or_none()
        topic = Topic(module_id=mod.id, slug="plain-test", title="Plain Test", description="", status_id=status.id, created_by=user.id)
        session.add(topic)
        await session.flush()
        topic_id = topic.id
        # Save without entities (plain text)
        service = TopicEditorService(session)
        await service.save_section(topic_id, "plain_section", "Just plain text", [])
        # Retrieve raw storage – should be plain string, not JSON
        raw = await service.get_section_content(topic_id, "plain_section")
        assert raw == "Just plain text"
        # Decode should return same text and empty list
        decoded_text, decoded_entities = decode_section_content(raw)
        assert decoded_text == "Just plain text"
        assert decoded_entities == []
        rendered = apply_entities_to_html(decoded_text, decoded_entities)
        assert rendered == "Just plain text"

async def test_unsupported_entity_fallback():
    """Entities that are not rendered (e.g., spoiler) should fallback to plain text."""
    await setup_db()
    async with _test_session_factory() as session:
        from src.models.module import Module
        from src.models.content_status import ContentStatus
        from src.models.user import User
        from src.models.topic import Topic
        from sqlalchemy import select
        mod = (await session.execute(select(Module).where(Module.slug == "drugs"))).scalar_one_or_none()
        status = (await session.execute(select(ContentStatus).where(ContentStatus.name == "draft"))).scalar_one_or_none()
        user = (await session.execute(select(User).where(User.telegram_id == 1330250174))).scalar_one_or_none()
        topic = Topic(module_id=mod.id, slug="unsup-test", title="Unsupported Test", description="", status_id=status.id, created_by=user.id)
        session.add(topic)
        await session.flush()
        topic_id = topic.id
        txt = "SpoilerTest"
        entities = [MessageEntity(type='spoiler', offset=0, length=10)]
        service = TopicEditorService(session)
        await service.save_section(topic_id, "unsup", txt, entities)
        raw = await service.get_section_content(topic_id, "unsup")
        decoded_text, decoded_entities = decode_section_content(raw)
        rendered = apply_entities_to_html(decoded_text, decoded_entities)
        # Spoiler should be ignored -> plain escaped text
        assert rendered == txt
        assert "<spoiler>" not in rendered
