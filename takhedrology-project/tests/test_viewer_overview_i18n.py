"""Regression tests: topic-overview UI chrome localization in viewer.py.

Verifies the audit-identified hardcoded English UI labels are now rendered via
i18n keys in both English and Arabic, with placeholders preserved, and that the
viewer overview still wires the references heading through the key.
"""

import os
import sys
from pathlib import Path
from types import SimpleNamespace

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.i18n import Keys, get_service, t  # noqa: E402

get_service()

from src.handlers.viewer import _format_topic_message  # noqa: E402


def _assert_eni18n(key, lang, expected, **kw):
    assert t(key, lang=lang, **kw) == expected


def test_viewer_media_labels_en():
    _assert_eni18n(Keys.VIEWER_GALLERY, "en", "🖼 Gallery (3)", count=3)
    _assert_eni18n(Keys.VIEWER_VIDEOS, "en", "🎥 Videos (2)", count=2)
    _assert_eni18n(Keys.VIEWER_DOCUMENTS, "en", "📄 Documents (5)", count=5)


def test_viewer_media_labels_ar():
    _assert_eni18n(Keys.VIEWER_GALLERY, "ar", "🖼 معرض (3)", count=3)
    _assert_eni18n(Keys.VIEWER_VIDEOS, "ar", "🎥 فيديوهات (2)", count=2)
    _assert_eni18n(Keys.VIEWER_DOCUMENTS, "ar", "📄 مستندات (5)", count=5)


def test_viewer_media_heading_preserves_items():
    items = "🖼 Gallery (1) · 🎥 Videos (2)"
    assert t(Keys.VIEWER_MEDIA_HEADING, lang="en", items=items) == f"\n\n<b>Media:</b> {items}"
    items_ar = "🖼 معرض (1)"
    assert (
        t(Keys.VIEWER_MEDIA_HEADING, lang="ar", items=items_ar)
        == f"\n\n<b>الوسائط:</b> {items_ar}"
    )


def test_viewer_references_title_preserves_count():
    assert t(Keys.VIEWER_REFERENCES_TITLE, lang="en", count=4) == "📖 References (4)"
    assert t(Keys.VIEWER_REFERENCES_TITLE, lang="ar", count=4) == "المراجع (4)"


def test_viewer_mcq_summary_preserves_count():
    assert (
        t(Keys.VIEWER_MCQ_SUMMARY, lang="en", count=3)
        == "\n<b>MCQs:</b> 📝 3 question(s) — tap Quiz below to practice"
    )
    assert (
        t(Keys.VIEWER_MCQ_SUMMARY, lang="ar", count=3)
        == "\n<b>أسئلة الاختبار:</b> 📝 3 سؤال — اضغط على الاختبار أدناه للتدرب"
    )


def test_viewer_ref_open_preserves_index():
    assert t(Keys.VIEWER_REF_OPEN, lang="en", i=2) == "[2] Open"
    assert t(Keys.VIEWER_REF_OPEN, lang="ar", i=2) == "[2] فتح"


def test_format_topic_message_uses_key_for_references_heading():
    """Behavior preservation: the overview references heading is localized."""
    topic = SimpleNamespace(
        title="Test Topic",
        description=None,
        module=SimpleNamespace(icon="📖"),
    )

    ref = SimpleNamespace(
        authors="A. Author",
        title="A Title",
        journal="J",
        year="2020",
        volume="1",
        pages="10",
        doi=None,
        url=None,
    )

    text = _format_topic_message(
        topic,
        module_slug="protocols",
        sections_data={},
        lang="ar",
        references=[ref],
        mcq_count=0,
    )
    heading = t(Keys.VIEWER_REFERENCES_TITLE, lang="ar", count=1)
    assert heading in text
    assert "📖 References (1)" not in text
