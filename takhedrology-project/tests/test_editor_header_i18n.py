"""Regression tests: localization of the Topic Editor header labels.

Verifies the four user-facing Editor Header labels ("Module:", "Status:",
"Completion:", "Last Updated:") are rendered via i18n keys in both English
and Arabic, while the displayed data values after each label are preserved
exactly.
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

from src.keyboards.editor import build_editor_header  # noqa: E402


def _make_topic():
    return SimpleNamespace(
        title="Propofol",
        module=SimpleNamespace(display_name="Antiarrhythmics"),
        status=SimpleNamespace(display_name="Published"),
        updated_at=SimpleNamespace(strftime=lambda _fmt: "2024-03-01"),
    )


def test_header_completion_preserves_bar_and_pct():
    text = t(Keys.EDITOR_HEADER_COMPLETION, lang="en", bar="████████░░", pct=80)
    assert text == "📊 Completion: ████████░░ 80%"
    text_ar = t(Keys.EDITOR_HEADER_COMPLETION, lang="ar", bar="████████░░", pct=80)
    assert text_ar == "📊 الاكتمال: ████████░░ 80%"


def test_header_labels_en_match_original():
    header = build_editor_header(_make_topic(), 80, lang="en")
    lines = header.split("\n")
    assert "📂 Module: Antiarrhythmics" in lines
    assert "📋 Status: Published" in lines
    assert "📊 Completion: ████████░░ 80%" in lines
    assert "🕐 Last Updated: 2024-03-01" in lines


def test_header_labels_ar_localized_values_preserved():
    header = build_editor_header(_make_topic(), 80, lang="ar")
    assert "📂 الوحدة: Antiarrhythmics" in header
    assert "📋 الحالة: Published" in header
    assert "📊 الاكتمال: ████████░░ 80%" in header
    assert "🕐 آخر تحديث: 2024-03-01" in header
    assert "Module: " not in header
    assert "Status: " not in header
    assert "Completion: " not in header
    assert "Last Updated: " not in header


def test_header_preserves_missing_values_placeholder():
    topic = SimpleNamespace(title="T", module=None, status=None, updated_at=None)
    header = build_editor_header(topic, 0, lang="en")
    assert "📂 Module: —" in header
    assert "📋 Status: —" in header
    assert "🕐 Last Updated: —" in header
