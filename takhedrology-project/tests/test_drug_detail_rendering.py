"""Regression tests: Drug Detail rendering must be consistent across paths.

All three Drug Detail display handlers must produce byte-identical text for the
same drug:
    - _show_drug_detail            (initial display from the section menu)
    - _show_drug_detail_reply      (after a text-based save)
    - _show_drug_detail_reply_callback (after a keyboard-based save)

They share ONE formatter: ``format_drug_detail_text``, and that formatter must
use the model ``*_display`` properties (human-readable labels) rather than raw
stored keys / JSON, so a drug renders the same no matter how it is reached.
"""

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock
import pytest

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine  # noqa: E402
from sqlalchemy.pool import NullPool  # noqa: E402

_TEST_DB_DIR = tempfile.mkdtemp(prefix="takhedrology_drug_render_")
_TEST_DB_PATH = os.path.join(_TEST_DB_DIR, "test.db")

_test_engine = create_async_engine(
    f"sqlite+aiosqlite:///{_TEST_DB_PATH}",
    echo=False,
    future=True,
    poolclass=NullPool,
)
_test_session_factory = async_sessionmaker(_test_engine, class_=AsyncSession, expire_on_commit=False)

import src.core.database.engine as _engine_mod  # noqa: E402
import src.models  # noqa: F401, E402  (registers all models)
from src.core.database.base import Base  # noqa: E402
from src.i18n import get_service  # noqa: E402

get_service()

from src.models.drug_detail import DrugDetail  # noqa: E402


@pytest.fixture(scope="module", autouse=True)
def _patch_engine():
    """Point the app's async_session_factory at a throwaway SQLite DB."""
    async def _setup():
        async with _test_engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

    original_engine = _engine_mod.engine
    original_factory = _engine_mod.async_session_factory
    _engine_mod.engine = _test_engine
    _engine_mod.async_session_factory = _test_session_factory
    try:
        asyncio.run(_setup())
        yield
    finally:
        asyncio.run(_test_engine.dispose())
        _engine_mod.engine = original_engine
        _engine_mod.async_session_factory = original_factory
        shutil.rmtree(_TEST_DB_DIR, ignore_errors=True)


def _make_detail(**overrides):
    """Build an in-memory DrugDetail with every display-relevant field set."""
    fields = {
        "generic_name": "Morphine",
        "trade_names": '["Morphine SR", "MST"]',
        "drug_class": "Opioid",
        "route": "IV",
        "pregnancy_category": "A",
        "controlled_drug": "II",
    }
    fields.update(overrides)
    return DrugDetail(topic_id=1, **fields)


def _context(title="Oxycodone"):
    ctx = MagicMock()
    ctx.user_data = {"editor_topic_title": title, "editor_topic_id": 1}
    return ctx


def _query():
    q = MagicMock()
    q.edit_message_text = AsyncMock()
    q.answer = AsyncMock()
    q.message = MagicMock()
    return q


def _update(query=None):
    u = MagicMock()
    msg = MagicMock()
    msg.reply_text = AsyncMock()
    msg.text = "/start"
    u.message = msg
    u.callback_query = query
    u.effective_user = MagicMock(id=123)
    return u


# ── Shared formatter correctness ─────────────────────────────────

@pytest.mark.asyncio
async def test_shared_formatter_uses_display_properties(monkeypatch):
    from src.handlers.editor import format_drug_detail_text

    detail = _make_detail()
    text = format_drug_detail_text("Oxycodone", detail)

    assert "Trade: Morphine SR, MST" in text          # display join, not raw JSON
    assert "Route: IV (Intravenous)" in text          # display label, not raw key
    assert "Pregnancy: A — No risk" in text           # display label, not raw key
    assert "Controlled: Schedule II" in text          # schedule display label
    # raw representations must NOT leak through
    assert '"Morphine SR' not in text                 # no raw JSON
    assert "Controlled: Schedule Schedule II" not in text
    assert "Pregnancy: A\n" not in text


@pytest.mark.asyncio
async def test_shared_formatter_empty_detail(monkeypatch):
    from src.handlers.editor import format_drug_detail_text

    text = format_drug_detail_text("Oxycodone", None)
    assert text == "💊 **Oxycodone**\n\nNo drug details configured yet."


@pytest.mark.asyncio
async def test_shared_formatter_omits_missing_optional_fields(monkeypatch):
    from src.handlers.editor import format_drug_detail_text

    detail = _make_detail(
        trade_names=None,
        route=None,
        pregnancy_category=None,
        controlled_drug=None,
    )
    text = format_drug_detail_text("Morphine", detail)
    assert "Trade:" not in text
    assert "Route:" not in text
    assert "Pregnancy:" not in text
    assert "Controlled:" not in text
    assert "Generic: Morphine" in text
    assert "Class: Opioid" in text


# ── All three handlers render identically ─────────────────────────

def _patch_repo_get(monkeypatch, detail):
    from src.repositories.drug_detail_repository import DrugDetailRepository

    mock = AsyncMock(return_value=detail)
    monkeypatch.setattr(DrugDetailRepository, "get_by_topic_id", mock)
    return mock


def _func(name):
    from src.handlers import editor as _editor

    return getattr(_editor, name)


@pytest.mark.asyncio
async def test_all_three_paths_render_identically_and_match_formatter(monkeypatch):
    from src.handlers.editor import format_drug_detail_text

    detail = _make_detail()
    _patch_repo_get(monkeypatch, detail)

    text_0 = format_drug_detail_text("Oxycodone", detail)

    # 1) _show_drug_detail (callback edit)
    q1 = _query()
    await _func("_show_drug_detail")(1, q1, "en", _context())
    t1 = q1.edit_message_text.await_args.kwargs["text"]

    # 2) _show_drug_detail_reply (message reply)
    upd2 = _update()
    await _func("_show_drug_detail_reply")(1, upd2, _context(), "en")
    t2 = upd2.message.reply_text.await_args.kwargs["text"]

    # 3) _show_drug_detail_reply_callback (callback edit)
    q3 = _query()
    await _func("_show_drug_detail_reply_callback")(1, q3, _context(), "en")
    t3 = q3.edit_message_text.await_args.kwargs["text"]

    assert t1 == text_0 == t3 == t2
    assert "IV (Intravenous)" in t1
    assert "Pregnancy: A — No risk" in t1
    assert "Trade: Morphine SR, MST" in t1


@pytest.mark.asyncio
async def test_all_three_paths_identical_for_empty_detail(monkeypatch):
    from src.handlers.editor import format_drug_detail_text

    _patch_repo_get(monkeypatch, None)
    text_0 = format_drug_detail_text("Oxycodone", None)

    q1 = _query()
    await _func("_show_drug_detail")(1, q1, "en", _context())
    t1 = q1.edit_message_text.await_args.kwargs["text"]

    upd2 = _update()
    await _func("_show_drug_detail_reply")(1, upd2, _context(), "en")
    t2 = upd2.message.reply_text.await_args.kwargs["text"]

    q3 = _query()
    await _func("_show_drug_detail_reply_callback")(1, q3, _context(), "en")
    t3 = q3.edit_message_text.await_args.kwargs["text"]

    assert t1 == t2 == t3 == text_0


@pytest.mark.asyncio
async def test_heading_and_hardcoded_labels_preserved(monkeypatch):
    """Headings/labels (not i18n) are shared verbatim across all paths."""
    from src.handlers.editor import format_drug_detail_text

    detail = _make_detail()
    _patch_repo_get(monkeypatch, detail)
    canonic = format_drug_detail_text("Oxycodone", detail)

    q1 = _query()
    await _func("_show_drug_detail")(1, q1, "en", _context())
    assert q1.edit_message_text.await_args.kwargs["text"] == canonic
    assert "💊 **Oxycodone**" in canonic
    for label in ("Generic:", "Trade:", "Class:", "Route:", "Pregnancy:", "Controlled:"):
        assert label in canonic
