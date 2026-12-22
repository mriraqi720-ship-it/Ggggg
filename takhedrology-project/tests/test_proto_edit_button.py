"""Regression test: the admin "Edit" button on the prototype section view.

The button label must come from the i18n system (``Keys.PROTO_EDIT``) rather than
being a hardcoded English string, while preserving the exact callback_data and
button behavior.
"""

import os
import sys
from pathlib import Path

os.environ["TAKHEDROLOGY_TESTING"] = "1"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from src.i18n import Keys, get_service, t  # noqa: E402

get_service()

from src.keyboards.proto import get_proto_section_keyboard, get_proto_overview_keyboard  # noqa: E402


def _edit_button(kb):
    for row in kb.inline_keyboard:
        for btn in row:
            if btn.callback_data.startswith("proto.edit:"):
                return btn
    return None


def test_proto_edit_button_localized_en():
    kb = get_proto_section_keyboard(42, lang="en", is_admin=True, section_key="mechanism")
    btn = _edit_button(kb)
    assert btn is not None
    assert btn.callback_data == "proto.edit:42:mechanism"
    assert btn.text == t(Keys.PROTO_EDIT, lang="en")  # "✏️ Edit"


def test_proto_edit_button_localized_ar():
    kb = get_proto_section_keyboard(42, lang="ar", is_admin=True, section_key="mechanism")
    btn = _edit_button(kb)
    assert btn is not None
    assert btn.callback_data == "proto.edit:42:mechanism"
    assert btn.text == t(Keys.PROTO_EDIT, lang="ar")  # "✏️ تعديل"


def test_proto_edit_button_only_for_admin_with_section():
    kb = get_proto_section_keyboard(42, lang="en", is_admin=False, section_key="mechanism")
    assert _edit_button(kb) is None
    kb = get_proto_section_keyboard(42, lang="en", is_admin=True, section_key=None)
    assert _edit_button(kb) is None


def test_proto_edit_button_preserves_back_button():
    kb = get_proto_section_keyboard(42, lang="en", is_admin=True, section_key="mechanism")
    texts = [b.text for row in kb.inline_keyboard for b in row]
    callbacks = [b.callback_data for row in kb.inline_keyboard for b in row]
    assert t(Keys.PROTO_BACK, lang="en") in texts
    assert "proto.view:42" in callbacks


def _overview_callbacks(kb):
    return [b.callback_data for row in kb.inline_keyboard for b in row]


def test_overview_drug_details_edit_for_admin_drugs_module():
    kb = get_proto_overview_keyboard(42, "drugs", ["general_info"], is_admin=True)
    callbacks = _overview_callbacks(kb)
    assert "proto.edit:42:drug_detail" in callbacks
    assert "proto.edit:42:general_info" in callbacks


def test_overview_no_drug_details_edit_for_non_drugs_module():
    kb = get_proto_overview_keyboard(42, "airway", ["general_info"], is_admin=True)
    callbacks = _overview_callbacks(kb)
    assert "proto.edit:42:drug_detail" not in callbacks
    assert "proto.edit:42:general_info" in callbacks


def test_overview_no_edit_controls_for_non_admin():
    kb = get_proto_overview_keyboard(42, "drugs", ["general_info"], is_admin=False)
    callbacks = _overview_callbacks(kb)
    assert "proto.edit:42:drug_detail" not in callbacks
    assert "proto.edit:42:general_info" not in callbacks


def test_overview_general_info_edit_only_when_populated():
    kb = get_proto_overview_keyboard(42, "drugs", [], is_admin=True)
    callbacks = _overview_callbacks(kb)
    assert "proto.edit:42:drug_detail" in callbacks
    assert "proto.edit:42:general_info" not in callbacks
