"""Medical Calculators handler — form-based input flow with per-field editing."""

from __future__ import annotations

import html
import json
import logging
import re
from pathlib import Path
from typing import Any

from telegram import Update
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from src.calculators.definitions import CalculatorDef, CalculatorInput
from src.calculators.registry import get_calculator, get_enabled_calculators
import src.core.database.engine as database_engine
from src.i18n import Keys, t
from src.keyboards.calculator import (
    format_display_value,
    get_calculator_form_keyboard,
    get_calculator_input_keyboard,
    get_calculator_list_keyboard,
    get_calculator_prompt_keyboard,
    get_calculator_result_keyboard,
)
from src.keyboards.main_menu import get_main_menu_keyboard
from src.models.calculator_config import CalculatorConfig
from src.services.calculator_content_service import (
    SECTION_ASSESSMENT,
    SECTION_CASE_DATA,
    SECTION_REFERENCES,
    SECTION_RESULTS,
    content_service,
)
from src.services.media_service import resolve_image_input
from src.states.calculator import CalculatorState
from src.utils.messaging import edit_or_resend_text, is_not_modified

logger = logging.getLogger(__name__)


def _get_user_lang(context: ContextTypes.DEFAULT_TYPE) -> str:
    return context.user_data.get("language_code", "en")


def _is_input_required(inp: CalculatorInput, values: dict[str, Any]) -> bool:
    """Check if an input is required based on its condition."""
    if inp.condition is None:
        return True
    for key, required_value in inp.condition.items():
        if values.get(key) != required_value:
            return False
    return True


def _get_required_keys(calc: CalculatorDef, values: dict[str, Any]) -> list[str]:
    """Return input keys that are actually required given current values."""
    return [inp.key for inp in calc.inputs if _is_input_required(inp, values)]


def _get_missing_keys(calc: CalculatorDef, values: dict[str, Any]) -> list[str]:
    """Return keys that MUST have a value before calculating but don't.

    Like :func:`_get_required_keys` but excludes ``optional`` inputs —
    they stay visible in the form yet never block the Calculate action.
    """
    return [
        inp.key for inp in calc.inputs
        if _is_input_required(inp, values)
        and not inp.optional
        and (inp.key not in values or values[inp.key] is None)
    ]


def _get_input_name(inp: CalculatorInput, lang: str) -> str:
    """Get translated display name for an input."""
    return t(inp.name_key, lang=lang) if inp.name_key else inp.name


_EXTRA_ERROR_KEYS = {
    "Diastolic pressure must be less than systolic pressure.": "calc.errors.map.extra_0",
    "Weight is required for infants.": "calc.errors.ett.extra_0",
    "Age is required for children >1 year.": "calc.errors.ett.extra_1",
    "Age in months must be between 1 and 60.": "calc.errors.pediatric_weight.extra_0",
    "Age in years must be between 0.1 and 12.": "calc.errors.pediatric_weight.extra_1",
}


def _tr_or(key: str, fallback: str, lang: str | None) -> str:
    """Localized string with key-echo fallback; English returns fallback unchanged."""
    if not lang or lang == "en":
        return fallback
    translated = t(key, lang=lang)
    return fallback if translated == key else translated


def _calc_title(config: Any, lang: str | None) -> str:
    """Localized calculator title (English keeps the stored config name)."""
    return _tr_or(f"calc.names.{config.calculator_slug}", config.name, lang)


def _calc_list_title(config: Any, lang: str | None) -> str:
    """Short English label for list buttons; falls back to the full title."""
    key = f"calc.names_short.{config.calculator_slug}"
    translated = t(key, lang=lang)
    if translated != key:
        return translated
    return _calc_title(config, lang)


def _input_error_text(slug: str, inp: CalculatorInput, lang: str | None) -> str:
    """Localized validation message for a single input."""
    return _tr_or(f"calc.errors.{slug}.{inp.key}", inp.error_msg, lang)


def _localized_error_list(calc: Any, errors: list[str], lang: str | None) -> list[str]:
    """Localize validate()/extra_validate() messages, preserving order and format."""
    if not errors or not lang or lang == "en":
        return errors
    by_msg = {inp.error_msg: inp.key for inp in calc.inputs}
    localized = []
    for msg in errors:
        key = (
            f"calc.errors.{calc.slug}.{by_msg[msg]}"
            if msg in by_msg
            else _EXTRA_ERROR_KEYS.get(msg)
        )
        localized.append(_tr_or(key, msg, lang) if key else msg)
    return localized


def _remember_form_message(context: ContextTypes.DEFAULT_TYPE, message: Any) -> None:
    """Track the bot message that currently carries the calculator UI."""
    if message is not None and getattr(message, "chat_id", None) is not None:
        context.user_data["calc_form_chat_id"] = message.chat_id
        context.user_data["calc_form_message_id"] = message.message_id


async def _load_enabled_calculators_from_db() -> list[CalculatorConfig]:
    """Load enabled calculator configs from DB, ordered by display_order."""
    async with database_engine.async_session_factory() as session:
        from sqlalchemy import select
        result = await session.execute(
            select(CalculatorConfig)
            .where(CalculatorConfig.enabled.is_(True))
            .order_by(CalculatorConfig.display_order)
        )
        return list(result.scalars().all())


async def _load_config_by_slug(slug: str) -> CalculatorConfig | None:
    """Load a single calculator config by slug."""
    async with database_engine.async_session_factory() as session:
        from sqlalchemy import select
        result = await session.execute(
            select(CalculatorConfig).where(CalculatorConfig.calculator_slug == slug)
        )
        return result.scalar_one_or_none()


async def _load_calculator_cover(config: CalculatorConfig) -> Any | None:
    """Resolve the configured cover image for a calculator, or None.

    The cover reference lives on the calculator configuration (the
    admin-managed presentation metadata), never inside an input handler.
    """
    from src.models.media import Media

    cover_id = getattr(config, "cover_media_id", None)
    if not isinstance(cover_id, int) or cover_id <= 0:
        return None
    async with database_engine.async_session_factory() as session:
        from sqlalchemy import select
        result = await session.execute(
            select(Media).where(
                Media.id == cover_id,
                Media.is_active.is_(True),
            )
        )
        return result.scalar_one_or_none()


def _format_form_text(calc: CalculatorDef, config: CalculatorConfig, values: dict[str, Any], lang: str = "en") -> str:
    """Build the calculator form display text with translated input names."""
    lines = [f"<b>{_calc_title(config, lang)}</b>"]
    lines.append("")
    for inp in calc.inputs:
        if not _is_input_required(inp, values):
            continue
        val = values.get(inp.key)
        name = _get_input_name(inp, lang) + inp.range_hint()
        if inp.optional:
            name += f" {t(Keys.CALC_INPUT_OPTIONAL, lang=lang)}"
        if val is not None:
            shown = format_display_value(val)
            lines.append(f"  <b>{html.escape(name)}</b>: <code>{shown}</code>")
        else:
            lines.append(f"  <b>{html.escape(name)}</b>")
    return "\n".join(lines)


def _strip_heading_colon(text: str) -> str:
    """Strip exactly one trailing ASCII or full-width colon from a heading."""
    if text.endswith(":") or text.endswith("\uff1a"):
        return text[:-1]
    return text


def _dedupe_unit(label: str, unit: str) -> str:
    """Return ``" {unit}"`` unless the label already contains it standalone.

    Matching is token-based (word boundaries, Unicode-aware) and
    case-insensitive, so ``"Weight (kg)"`` suppresses ``kg`` while
    ``"weightkg"`` does not. Stored content is never modified.
    """
    if not unit:
        return ""
    pattern = rf"(?<!\w){re.escape(unit)}(?!\w)"
    if re.search(pattern, label, re.IGNORECASE):
        return ""
    return f" {unit}"


def _split_reference(text: str) -> list[str]:
    """Turn compact ``'; '-separated`` references into bullets.

    Falls back to the untouched paragraph whenever the split is unsafe:
    fewer than two segments or any segment longer than 60 characters.
    Newlines and segment wording are preserved verbatim.
    """
    segments = text.split("; ")
    if len(segments) < 2 or any(len(segment) > 60 for segment in segments):
        return [text]
    return [f"• {segment}" for segment in segments]


# ══════════════════════════════════════════════════════════════════
# Acid–Base Balance — dedicated presentation
#
# Step-by-step analysis per the final UI specification. Every threshold,
# formula and classification is the EXISTING one (pH 7.35/7.45, HCO₃
# 22/26, Winter expected PaCO₂ ± 2, AG 8/12). The single presentation-
# level refinement: when pH lies inside the normal band, the primary
# disorder side resolves by which side of the 7.4 midpoint it is on —
# the exact reasoning of the source material ("the pH is on the acid
# side of 7.4").
# ══════════════════════════════════════════════════════════════════

_AB_CASE_ROWS: tuple[tuple[str, str, str], ...] = (
    ("ph", "pH", ""),
    ("paco2", "PaCO\u2082", "mmHg"),
    ("hco3", "HCO\u2083\u207b", "mEq/L"),
    ("na", "Na\u207a", "mEq/L"),
    ("cl", "Cl\u207b", "mEq/L"),
)

_AB_EXPECTED_FORMULA = "Expected PaCO\u2082 = 1.5 \u00d7 HCO\u2083 + 8 \u00b1 2"
_AB_AG_FORMULA = "AG = Na \u2212 (Cl + HCO\u2083)"

# Absolute PaCO\u2082 classification bands (mmHg): the respiratory disorder is
# identified from the measured value; Winter\'s formula judges only how
# appropriate the compensation is.
_AB_PACO2_HIGH = 45.0
_AB_PACO2_LOW = 35.0

_RESP_ACIDOSIS = "Respiratory Acidosis"
_RESP_ALKALOSIS = "Respiratory Alkalosis"
_MET_ACIDOSIS = "Metabolic Acidosis"
_MET_ALKALOSIS = "Metabolic Alkalosis"
_HAGMA = "High Anion Gap Metabolic Acidosis"
_NON_AG_MA = "Non-Anion Gap Metabolic Acidosis"


def _AB_RANGE(lo: float, hi: float) -> str:
    def f(x: float) -> str:
        return format_display_value(round(x, 1))
    return f"{f(lo)}\u2013{f(hi)}"


def _format_acid_base_result(calc: CalculatorDef, config: CalculatorConfig, values: dict[str, Any], lang: str = "en") -> str:
    """Acid–Base analysis pipeline matching the canonical output structure.

    INPUT → pH classification → primary disorder → Anion Gap (when
    Na/Cl supplied) → Compensation (Winter for metabolic primary;
    acute/chronic HCO₃⁻ bands evaluated internally for respiratory
    primary) → Delta AG (when AG elevated) → mixed-disorder detection
    → final result list. All thresholds are the project's existing
    ones; the respiratory primary is classified from the absolute
    PaCO₂ band while compensation formulas only judge adequacy.
    """
    from src.calculators.definitions import _acid_base_metrics

    m = _acid_base_metrics(values)
    title = content_service.get_title(calc.slug, lang, config.name)
    lines = [f"<b>{_strip_heading_colon(title)}</b>"]

    def _ann(key: str) -> str | None:
        return content_service.get_annotation(calc.slug, lang, key)

    ord1 = t(Keys.CALC_AB_STEP_FIRST, lang=lang)
    ord2 = t(Keys.CALC_AB_STEP_SECOND, lang=lang)
    ord3 = t(Keys.CALC_AB_STEP_THIRD, lang=lang)
    ord4 = t(Keys.CALC_AB_STEP_FOURTH, lang=lang)
    ord5 = t(Keys.CALC_AB_STEP_FIFTH, lang=lang)
    tp = t(Keys.CALC_AB_TOPIC_PH, lang=lang)
    tprim = t(Keys.CALC_AB_TOPIC_PRIMARY, lang=lang)
    tag = t(Keys.CALC_AB_TOPIC_AG, lang=lang)
    tcomp = t(Keys.CALC_AB_TOPIC_COMPENSATION, lang=lang)
    tdelta = t(Keys.CALC_AB_TOPIC_DELTA, lang=lang)

    # ---- disorder detection ------------------------------------------
    ra = m["paco2"] > _AB_PACO2_HIGH
    ralk = m["paco2"] < _AB_PACO2_LOW
    ma = m["hco3"] < 22
    malk = m["hco3"] > 26
    ag_elevated = m["ag"] is not None and m["ag"] > 12
    resp_appropriate = abs(m["paco2"] - m["expected_paco2"]) <= 2

    if m["ph"] < 7.35:
        ph_word = t(Keys.CALC_AB_PH_ACIDEMIA, lang=lang)
        acid_direction = True
    elif m["ph"] > 7.45:
        ph_word = t(Keys.CALC_AB_PH_ALKALEMIA, lang=lang)
        acid_direction = False
    else:
        ph_word = t(Keys.CALC_AB_PH_NORMAL, lang=lang)
        acid_direction = m["ph"] < 7.40

    acid_side = [d for d in (_RESP_ACIDOSIS, _MET_ACIDOSIS)
                 if (ra if d == _RESP_ACIDOSIS else ma)]
    alk_side = [d for d in (_RESP_ALKALOSIS, _MET_ALKALOSIS)
                if (ralk if d == _RESP_ALKALOSIS else malk)]
    direction_side = acid_side if acid_direction else alk_side
    opposite_side = alk_side if acid_direction else acid_side
    mixed = len(acid_side) == 2 or len(alk_side) == 2
    primary = direction_side[0] if direction_side else None

    if resp_appropriate:
        associated: list[str] = []
    else:
        associated = list(opposite_side)

    extra_from_comp: str | None = None
    extra_from_delta: str | None = None

    # ---- case data -----------------------------------------------------
    lines.append("")
    lines.append(f"<b>{_strip_heading_colon(content_service.get_section(calc.slug, lang, SECTION_CASE_DATA))}</b>")
    for key, symbol, unit in _AB_CASE_ROWS:
        val = values.get(key)
        if val is None:
            continue
        shown = html.escape(str(format_display_value(val)))
        prefix = t(Keys.CALC_AB_CASE_PREFIX, lang=lang, symbol=symbol)
        suffix = f" {unit}" if unit else ""
        lines.append(f"\u2022 {html.escape(prefix)} <code>{shown}</code>{suffix}")
    ann = _ann(SECTION_CASE_DATA)
    if ann:
        lines.extend(ann.split("\n"))

    lines.append("")
    lines.append(f"<b>{_strip_heading_colon(t(Keys.CALC_AB_SECTION_ANALYSIS, lang=lang))}</b>")

    # ── أولاً — pH classification ──────────────────────────────────────
    lines.append(f"\u2022 {ord1} \u2014 {tp}")
    ph_val = format_display_value(m["ph"])
    if m["ph"] < 7.35:
        ph_explain = t(Keys.CALC_AB_PH_EXPLAIN_LOW, lang=lang, val=ph_val)
    elif m["ph"] > 7.45:
        ph_explain = t(Keys.CALC_AB_PH_EXPLAIN_HIGH, lang=lang, val=ph_val)
    else:
        ph_explain = t(Keys.CALC_AB_PH_EXPLAIN_NORMAL, lang=lang, val=ph_val)
    lines.append(html.escape(str(ph_explain)))
    lines.append("")

    # ── ثانياً — primary disorder ──────────────────────────────────────
    lines.append(f"\u2022 {ord2} \u2014 {tprim}")
    if not (acid_side or alk_side):
        lines.append(html.escape(t(Keys.CALC_AB_PRIM_NONE, lang=lang)))
    elif primary == _MET_ACIDOSIS:
        lines.append(html.escape(str(t(Keys.CALC_AB_PRIM_EXPLAIN_HCO3_LOW, lang=lang,
                     val=format_display_value(m["hco3"])))))
    elif primary == _MET_ALKALOSIS:
        lines.append(html.escape(str(t(Keys.CALC_AB_PRIM_EXPLAIN_HCO3_HIGH, lang=lang,
                     val=format_display_value(m["hco3"])))))
    elif primary == _RESP_ACIDOSIS:
        lines.append(html.escape(str(t(Keys.CALC_AB_PRIM_EXPLAIN_PACO2_HIGH, lang=lang,
                     val=format_display_value(m["paco2"])))))
    elif primary == _RESP_ALKALOSIS:
        lines.append(html.escape(str(t(Keys.CALC_AB_PRIM_EXPLAIN_PACO2_LOW, lang=lang,
                     val=format_display_value(m["paco2"])))))
    lines.append("")

    # ── ثالثاً — Anion Gap (only with Na & Cl) ─────────────────────────
    if m["ag"] is not None:
        lines.append(f"\u2022 {ord3} \u2014 {tag}")
        ag_val = format_display_value(round(m["ag"], 1))
        lines.append(f"AG = {ag_val} mEq/L")
        lines.append(html.escape(str(t(Keys.CALC_AB_AG_REFERENCE, lang=lang))))
        if m["ag"] > 12:
            ag_verdict = t(Keys.CALC_AB_AG_VERDICT_HIGH, lang=lang, val=ag_val)
        elif m["ag"] < 8:
            ag_verdict = t(Keys.CALC_AB_AG_VERDICT_LOW, lang=lang, val=ag_val)
        else:
            ag_verdict = t(Keys.CALC_AB_AG_VERDICT_NORMAL, lang=lang, val=ag_val)
        lines.append(html.escape(str(ag_verdict)))
        lines.append("")

    # ── رابعاً — compensation ──────────────────────────────────────────
    if primary is not None:
        lines.append(f"\u2022 {ord4} \u2014 {tcomp}")
        if primary in (_MET_ACIDOSIS, _MET_ALKALOSIS):
            lo = m["expected_paco2"] - 2
            hi = m["expected_paco2"] + 2
            lines.append(f"<b>{t(Keys.CALC_AB_COMP_WINTERS_TITLE, lang=lang)}</b>")
            lines.append(
                t(Keys.CALC_AB_COMP_EXPECTED_LINE, lang=lang,
                    exp=format_display_value(round(m["expected_paco2"], 1)))
            )
            lines.append(
                html.escape(str(t(Keys.CALC_AB_COMP_RANGE_SENTENCE, lang=lang,
                                    lo=format_display_value(round(lo, 1)),
                                    hi=format_display_value(round(hi, 1)))))
            )
            if resp_appropriate:
                verdict_key = Keys.CALC_AB_COMP_MEASURED_WITHIN
            elif m["paco2"] > hi:
                verdict_key = Keys.CALC_AB_COMP_MEASURED_ABOVE
                extra_from_comp = _RESP_ACIDOSIS
            else:
                verdict_key = Keys.CALC_AB_COMP_MEASURED_BELOW
                extra_from_comp = _RESP_ALKALOSIS
            verdict = str(t(verdict_key, lang=lang,
                            val=format_display_value(m["paco2"])))
            lines.append(html.escape(verdict))
        else:
            # Respiratory primary: present the clinical conclusion with
            # the expected compensation range for context.
            delta_p = m["paco2"] - 40.0
            acute_mid = 24.0 + delta_p / 10.0
            chronic_mid = 24.0 + delta_p / 10.0 * 3.5
            acute_lo, acute_hi = acute_mid - 2, acute_mid + 2
            chronic_lo, chronic_hi = chronic_mid - 2, chronic_mid + 2
            hco3 = m["hco3"]
            in_acute = acute_lo <= hco3 <= acute_hi
            in_chronic = chronic_lo <= hco3 <= chronic_hi
            lo_str = format_display_value(round(chronic_lo, 1))
            hi_str = format_display_value(round(chronic_hi, 1))
            hco3_str = format_display_value(m["hco3"])
            if in_acute or in_chronic:
                verdict = str(t(Keys.CALC_AB_COMP_RESP_OK, lang=lang,
                                val=hco3_str, lo=lo_str, hi=hi_str))
            elif primary == _RESP_ACIDOSIS:
                if hco3 > chronic_hi:
                    verdict_key = Keys.CALC_AB_COMP_RESP_EXTRA_ALK
                else:
                    verdict_key = Keys.CALC_AB_COMP_RESP_EXTRA_ACID
                verdict = str(t(verdict_key, lang=lang,
                                val=hco3_str, lo=lo_str, hi=hi_str))
            else:
                if hco3 < chronic_lo:
                    verdict_key = Keys.CALC_AB_COMP_RESP_EXTRA_ACID
                else:
                    verdict_key = Keys.CALC_AB_COMP_RESP_EXTRA_ALK
                verdict = str(t(verdict_key, lang=lang,
                                val=hco3_str, lo=lo_str, hi=hi_str))
            lines.append(html.escape(verdict))
            if not (in_acute or in_chronic):
                if verdict_key == Keys.CALC_AB_COMP_RESP_EXTRA_ACID:
                    extra_from_comp = _MET_ACIDOSIS
                elif verdict_key == Keys.CALC_AB_COMP_RESP_EXTRA_ALK:
                    extra_from_comp = _MET_ALKALOSIS
        lines.append("")

    # ── خامساً — Delta AG / Corrected HCO₃⁻ (only when AG elevated) ──
    if ag_elevated:
        lines.append(f"\u2022 {ord5} \u2014 {tdelta}")
        lines.append(
            t(Keys.CALC_AB_DELTA_LINE, lang=lang,
                delta=format_display_value(round(m["delta_ag"], 1)))
        )
        lines.append(
            t(Keys.CALC_AB_DELTA_CORRECTED_LINE, lang=lang,
                corr=format_display_value(round(m["corrected_hco3"], 1)))
        )
        corr = m["corrected_hco3"]
        if corr > 26:
            verdict = str(t(Keys.CALC_AB_DELTA_HIGH, lang=lang))
            extra_from_delta = _MET_ALKALOSIS
        elif corr < 22:
            verdict = str(t(Keys.CALC_AB_DELTA_LOW, lang=lang))
            extra_from_delta = _NON_AG_MA
        else:
            verdict = str(t(Keys.CALC_AB_DELTA_MID, lang=lang))
        lines.append(html.escape(verdict))
        lines.append("")

    ann = _ann(SECTION_RESULTS)
    if ann:
        lines.extend(ann.split("\n"))

    # ---- final result --------------------------------------------------
    items: list[str] = []
    if ag_elevated:
        items.append(_HAGMA)
    if primary is not None:
        if primary == _MET_ACIDOSIS and ag_elevated:
            pass  # already represented by High Anion Gap Metabolic Acidosis
        elif primary == _MET_ACIDOSIS and m["ag"] is not None:
            name = _NON_AG_MA
            if name not in items:
                items.append(name)
        elif primary not in items:
            items.append(primary)
    for extra in (extra_from_comp, extra_from_delta):
        if extra and extra not in items:
            items.append(extra)

    lines.append("")
    lines.append(f"<b>{_strip_heading_colon(t(Keys.CALC_AB_SECTION_RESULT, lang=lang))}</b>")
    if not items:
        lines.append(f"\u2022 {t(Keys.CALC_AB_DX_NORMAL, lang=lang)}")
    else:
        if len(items) > 1:
            lines.append(f"\u2022 {t(Keys.CALC_AB_LBL_MIXED, lang=lang)}")
        for item in items:
            lines.append(f"\u2022 {item}")

    return "\n".join(lines)


def _format_ett_result(calc: CalculatorDef, config: CalculatorConfig, values: dict[str, Any], lang: str = "en") -> str:
    """ETT page: step-based Uncuffed/Cuffed/Depth layout (no assessment).

    Uses the shared ``_ett_components`` math so every branch (infant,
    child, adult) stays dynamic; references render through the normal
    DB/locale/definition fallback chain.
    """
    from src.calculators.definitions import _ett_components

    branch, uncuffed, cuffed, depth = _ett_components(values)
    title = content_service.get_title(calc.slug, lang, config.name)
    lines = [f"<b>{_strip_heading_colon(title)}</b>"]

    def _ann(key: str) -> str | None:
        return content_service.get_annotation(calc.slug, lang, key)

    lines.append("")
    lines.append(f"<b>{_strip_heading_colon(content_service.get_section(calc.slug, lang, SECTION_CASE_DATA))}</b>")
    for inp in calc.inputs:
        if not _is_input_required(inp, values):
            continue
        val = values.get(inp.key, "")
        if inp.optional and not val:
            continue
        name = _get_input_name(inp, lang)
        lines.append(
            f"\u2022 {html.escape(str(name))}: "
            f"<code>{html.escape(str(format_display_value(val)))}</code>"
            f"{_dedupe_unit(str(name), inp.unit)}"
        )
    ann = _ann(SECTION_CASE_DATA)
    if ann:
        lines.extend(ann.split("\n"))

    lines.append("")
    lines.append(f"<b>{_strip_heading_colon(t(Keys.CALC_SECTION_RESULT, lang=lang))}</b>")
    ord1 = t(Keys.CALC_AB_STEP_FIRST, lang=lang)
    ord2 = t(Keys.CALC_AB_STEP_SECOND, lang=lang)
    lines.append(f"\u2022 {ord1} \u2014 {t(Keys.CALC_ETT_LABEL_ID, lang=lang)}")
    lines.append(t(Keys.CALC_ETT_IF_UNCUFFED, lang=lang, val=uncuffed))
    lines.append(t(Keys.CALC_ETT_IF_CUFFED, lang=lang, val=cuffed))
    lines.append(f"\u2022 {ord2} \u2014 {t(Keys.CALC_ETT_LABEL_DEPTH, lang=lang)}")
    lines.append(t(Keys.CALC_ETT_DEPTH_VALUE, lang=lang, val=depth))
    ann = _ann(SECTION_RESULTS)
    if ann:
        lines.extend(ann.split("\n"))

    if calc.show_references and calc.reference:
        lines.append("")
        lines.append(
            f"<b>{_strip_heading_colon(content_service.get_section(calc.slug, lang, SECTION_REFERENCES))}</b>"
        )
        lines.extend(_split_reference(
            content_service.get_reference(calc.slug, lang, calc.reference)
        ))
    return "\n".join(lines)


_CUSTOM_RESULT_FORMATTERS: dict[str, Any] = {
    "acid_base_balance": _format_acid_base_result,
    "ett": _format_ett_result,
}


def _format_result(calc: CalculatorDef, config: CalculatorConfig, values: dict[str, Any], lang: str = "en") -> str:
    """Build the result display text with clinical interpretation (4 sections).

    Section order and visibility come from ``content_service.section_plan``
    (admin structure controls). With no stored rows the plan is the fixed
    historical order with everything visible, so output is unchanged.

    Calculators with a bespoke presentation (Acid\\u2013Base, ETT) are
    dispatched to their own formatter via ``_CUSTOM_RESULT_FORMATTERS``.
    """
    custom = _CUSTOM_RESULT_FORMATTERS.get(calc.slug)
    if custom:
        return custom(calc, config, values, lang=lang)

    result = calc.calculate(values)

    result_title = content_service.get_title(calc.slug, lang, config.name)
    lines = [f"<b>{_strip_heading_colon(result_title)}</b>"]

    assessment_lines: list[str] = []
    if calc.classify:
        status = calc.classify(values)
        if status:
            class_text = status.text
            if lang != "en":
                class_text = t(f"calc.classify.{status.text}", lang=lang)
            assessment_lines.append(f"{status.emoji} {class_text}")
    if calc.clinical_interpretation:
        interp = calc.clinical_interpretation(values, lang=lang)
        if interp:
            if assessment_lines:
                assessment_lines.append("")
            assessment_lines.append(interp)

    def _case_data_body() -> list[str]:
        body: list[str] = []
        for inp in calc.inputs:
            if not _is_input_required(inp, values):
                continue
            val = values.get(inp.key, "")
            if inp.optional and not val:
                continue
            name = _get_input_name(inp, lang)
            body.append(
                f"\u2022 {html.escape(str(name))}: "
                f"<code>{html.escape(str(format_display_value(val)))}</code>"
                f"{_dedupe_unit(str(name), inp.unit)}"
            )
        return body

    def _result_row(label: str, value: Any, unit: str, note: str, formula: str) -> list[str]:
        shown_label = str(label)
        row = [
            f"\u2022 {html.escape(shown_label)}: "
            f"<b>{html.escape(str(format_display_value(value)))}"
            f"{_dedupe_unit(shown_label, unit)}</b>"
        ]
        if note:
            row[0] += f" {html.escape(str(note))}"
        if formula and calc.formula_line:
            row.append(
                f"\u2022 {t(Keys.CALC_FORMULA_METHOD, lang=lang)} "
                f"<b><u>{formula}</u></b>"
            )
        return row

    def _results_body() -> list[str]:
        producer = getattr(calc, "extra_results", None)
        extras = list(producer(values, lang=lang)) if producer else []
        owns = getattr(calc, "results_exclusive", False) or any(
            str(extra.label) == str(result.label) for extra in extras
        )
        if owns:
            # Structured payload fully owns this section (e.g. multi-metric
            # calculators); the plain primary row would duplicate a metric.
            body: list[str] = []
            for extra in extras:
                body.extend(_result_row(
                    str(extra.label), extra.value, extra.unit,
                    extra.note, extra.formula_shown,
                ))
            return body
        primary_label = str(content_service.get_label(
            calc.slug, lang, result.label,
        ))
        body = _result_row(
            primary_label, result.value, result.unit,
            "", result.formula_shown,
        )
        for extra in extras:
            body.extend(_result_row(
                str(extra.label), extra.value, extra.unit,
                extra.note, extra.formula_shown,
            ))
        return body

    bodies = {
        SECTION_CASE_DATA: (_case_data_body, True),
        SECTION_RESULTS: (_results_body, True),
        # Definition-level presentation flags (UI only); the admin DB
        # visibility from section_plan applies on top of these.
        SECTION_ASSESSMENT: (
            lambda: assessment_lines or None,
            bool(assessment_lines) and calc.show_assessment,
        ),
        SECTION_REFERENCES: (
            lambda: _split_reference(
                content_service.get_reference(calc.slug, lang, calc.reference)
            ),
            bool(calc.reference) and calc.show_references,
        ),
    }

    for key, visible in content_service.section_plan(calc.slug, lang):
        if not visible:
            continue
        builder, enabled = bodies[key]
        if not enabled:
            continue
        body = builder()
        if body is None:
            continue
        lines.append("")
        heading = _strip_heading_colon(content_service.get_section(calc.slug, lang, key))
        lines.append(f"<b>{heading}</b>")
        lines.extend(body)
        # Admin-authored annotation appended AFTER dynamic rows so stored
        # content extends \\u2014 never replaces \\u2014 calculated output. Only the
        # dynamic sections take annotations; references already render
        # their own override via get_reference.
        if key in (SECTION_CASE_DATA, SECTION_RESULTS, SECTION_ASSESSMENT):
            annotation = content_service.get_annotation(calc.slug, lang, key)
            if annotation:
                lines.extend(annotation.split("\n"))

    return "\n".join(lines)


def _render_validation_errors(errors: list[str], lang: str) -> str:
    """Format validation errors as a bulleted list (bold + underlined)."""
    return (
        t(Keys.CALC_VALIDATION_ERRORS, lang=lang)
        + "\n"
        + "\n".join(f"• <b><u>{e}</u></b>" for e in errors)
    )


def _get_value_keys(config: CalculatorConfig) -> list[str]:
    """Extract input keys from the config's inputs_json."""
    try:
        inputs = json.loads(config.inputs_json)
        return [inp["key"] for inp in inputs]
    except (json.JSONDecodeError, KeyError):
        return []


def _get_input_names(config: CalculatorConfig) -> dict[str, str]:
    """Extract input key -> display name mapping from config."""
    try:
        inputs = json.loads(config.inputs_json)
        return {inp["key"]: inp.get("name", inp["key"]) for inp in inputs}
    except (json.JSONDecodeError, KeyError):
        return {}


# ══════════════════════════════════════════════════════════════════
# Entry: show calculator list
# ══════════════════════════════════════════════════════════════════


async def calculator_entry(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'module:calculators' — show list of enabled calculators."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    configs = await _load_enabled_calculators_from_db()
    if not configs:
        await edit_or_resend_text(
            query, context,
            t(Keys.CALC_EMPTY, lang=lang),
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return ConversationHandler.END

    # Only show calculators that have a registered implementation
    calc_dicts = []
    for cfg in configs:
        calc = get_calculator(cfg.calculator_slug)
        if calc:
            calc_dicts.append({
                "slug": cfg.calculator_slug,
                "name": _calc_list_title(cfg, lang),
                "description": cfg.description,
            })

    if not calc_dicts:
        await edit_or_resend_text(
            query, context,
            t(Keys.CALC_EMPTY, lang=lang),
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
        return ConversationHandler.END

    keyboard = get_calculator_list_keyboard(calc_dicts, lang=lang)
    text = f"<b>{t(Keys.CALC_TITLE, lang=lang)}</b>"
    await edit_or_resend_text(query, context, text, parse_mode="HTML", reply_markup=keyboard)
    return CalculatorState.LIST


async def calc_list_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'calc.list' — return to calculator list."""
    query = update.callback_query
    if not query or not query.from_user:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    configs = await _load_enabled_calculators_from_db()
    calc_dicts = []
    for cfg in configs:
        calc = get_calculator(cfg.calculator_slug)
        if calc:
            calc_dicts.append({
                "slug": cfg.calculator_slug,
                "name": _calc_list_title(cfg, lang),
                "description": cfg.description,
            })

    keyboard = get_calculator_list_keyboard(calc_dicts, lang=lang)
    text = f"<b>{t(Keys.CALC_TITLE, lang=lang)}</b>"
    await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
    return CalculatorState.LIST


# ══════════════════════════════════════════════════════════════════
# Select calculator → show form
# ══════════════════════════════════════════════════════════════════


async def calc_select_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'calc.select:SLUG' — show the calculator form."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    slug = query.data.replace("calc.select:", "")
    calc = get_calculator(slug)
    config = await _load_config_by_slug(slug)
    if not calc or not config:
        await query.edit_message_text(text=t(Keys.CALC_NOT_FOUND, lang=lang))
        return ConversationHandler.END

    # Clear any previous calculator state
    context.user_data.pop("calc_slug", None)
    context.user_data.pop("calc_values", None)
    context.user_data.pop("calc_editing_key", None)

    # Store calculator in context
    context.user_data["calc_slug"] = slug
    context.user_data["calc_values"] = {}

    required_keys = _get_required_keys(calc, {})
    text = _format_form_text(calc, config, {}, lang=lang)
    keyboard = get_calculator_form_keyboard(slug, required_keys, {}, lang=lang)

    # When the calculator has a configured cover image, send it first with
    # the form text (the warning/instruction) as the caption. This keeps the
    # instruction bundled with the image instead of a separate text message.
    cover = await _load_calculator_cover(config)
    if cover is not None:
        kind, value = resolve_image_input(cover)
        if kind != "none":
            try:
                message = query.message
                if message is not None:
                    await message.delete()
                if kind == "file_id":
                    sent = await context.bot.send_photo(
                        chat_id=message.chat.id,
                        photo=value,
                        caption=text,
                        parse_mode="HTML",
                        reply_markup=keyboard,
                    )
                else:
                    with Path(value).open("rb") as photo_file:
                        sent = await context.bot.send_photo(
                            chat_id=message.chat.id,
                            photo=photo_file,
                            caption=text,
                            parse_mode="HTML",
                            reply_markup=keyboard,
                        )
                _remember_form_message(context, sent)
                return CalculatorState.SHOW_FORM
            except Exception:
                logger.warning("Failed to send calculator cover photo for %s, falling back to text", slug)
            # Fallback: the source list message may already have been deleted.
            try:
                await query.edit_message_text(
                    text=text, parse_mode="HTML", reply_markup=keyboard,
                )
                _remember_form_message(context, query.message)
                return CalculatorState.SHOW_FORM
            except Exception:
                logger.exception("Cover photo fallback edit failed for calculator %s", slug)
                try:
                    fallback = await context.bot.send_message(
                        chat_id=query.message.chat.id,
                        text=text, parse_mode="HTML", reply_markup=keyboard,
                    )
                    _remember_form_message(context, fallback)
                    return CalculatorState.SHOW_FORM
                except Exception:
                    return ConversationHandler.END

    await query.edit_message_text(
        text=text, parse_mode="HTML", reply_markup=keyboard,
    )
    _remember_form_message(context, query.message)
    return CalculatorState.SHOW_FORM


# ══════════════════════════════════════════════════════════════════
# Edit field → prompt for value
# ══════════════════════════════════════════════════════════════════


async def calc_edit_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'calc.edit:SLUG:KEY' — prompt user to enter a value for this field."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("calc.edit:", "").split(":", 1)
    if len(parts) != 2:
        return ConversationHandler.END

    slug, key = parts
    calc = get_calculator(slug)
    config = await _load_config_by_slug(slug)
    if not calc or not config:
        await query.edit_message_text(text=t(Keys.CALC_NOT_FOUND, lang=lang))
        return ConversationHandler.END

    inp = calc.get_input(key)
    if not inp:
        return ConversationHandler.END

    context.user_data["calc_slug"] = slug
    context.user_data["calc_editing_key"] = key

    inp_name = _get_input_name(inp, lang)

    # If this is a choice input, show choices keyboard
    if inp.choices:
        keyboard = get_calculator_input_keyboard(slug, choices=inp.choices, choice_keys=inp.choice_keys, lang=lang)
        text = t(Keys.CALC_SELECT_PROMPT, lang=lang, name=inp_name)
        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        _remember_form_message(context, query.message)
        return CalculatorState.AWAIT_CHOICE

    # Numeric input — prompt user to type
    current_val = context.user_data.get("calc_values", {}).get(key, "")
    hint = t(Keys.CALC_INPUT_CURRENT, lang=lang, value=current_val, unit=inp.unit) if current_val else ""
    text = t(Keys.CALC_INPUT_PROMPT, lang=lang, name=inp_name, unit=inp.unit)
    if hint:
        text += f"\n{hint}"
    err = _input_error_text(slug, inp, lang)
    text += f"\n\n<b><u>{err}</u></b>"
    await query.edit_message_text(
        text=text, parse_mode="HTML",
        reply_markup=get_calculator_prompt_keyboard(slug, lang=lang),
    )
    _remember_form_message(context, query.message)
    return CalculatorState.AWAIT_INPUT


# ══════════════════════════════════════════════════════════════════
# Receive text input → validate → return to form
# ══════════════════════════════════════════════════════════════════


async def calc_receive_text(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle text message — validate and store the edited field value."""
    if not update.message or not update.effective_user:
        return ConversationHandler.END

    lang = _get_user_lang(context)
    slug = context.user_data.get("calc_slug")
    key = context.user_data.get("calc_editing_key")
    values = context.user_data.get("calc_values", {})

    if not slug or not key:
        await update.message.reply_text(text=t(Keys.CALC_SESSION_EXPIRED, lang=lang))
        return ConversationHandler.END

    calc = get_calculator(slug)
    config = await _load_config_by_slug(slug)
    if not calc or not config:
        await update.message.reply_text(text=t(Keys.CALC_NOT_FOUND, lang=lang))
        return ConversationHandler.END

    inp = calc.get_input(key)
    if not inp:
        return ConversationHandler.END

    text = update.message.text.strip()
    if not text:
        err = _input_error_text(slug, inp, lang)
        await update.message.reply_text(
            text=f"<b><u>{err}</u></b>\n\nPlease enter a value.",
            parse_mode="HTML",
        )
        return CalculatorState.AWAIT_INPUT

    try:
        value = float(text)
    except ValueError:
        msg = t(
            Keys.CALC_ENTER_VALID_NUMBER, lang=lang,
            error=f"<b><u>{_input_error_text(slug, inp, lang)}</u></b>",
        )
        await update.message.reply_text(text=msg, parse_mode="HTML")
        return CalculatorState.AWAIT_INPUT

    if value != value:  # NaN check
        msg = t(
            Keys.CALC_INVALID_VALUE, lang=lang,
            error=f"<b><u>{_input_error_text(slug, inp, lang)}</u></b>",
        )
        await update.message.reply_text(text=msg, parse_mode="HTML")
        return CalculatorState.AWAIT_INPUT

    if value < inp.min_value or value > inp.max_value:
        await update.message.reply_text(
            text=f"<b><u>{_input_error_text(slug, inp, lang)}</u></b>",
            parse_mode="HTML",
        )
        return CalculatorState.AWAIT_INPUT

    # Store value
    values[key] = value
    context.user_data["calc_values"] = values
    context.user_data.pop("calc_editing_key", None)

    # Return to form with only required fields, editing the existing
    # calculator message in place (the prompt we edited earlier).
    required_keys = _get_required_keys(calc, values)
    form_text = _format_form_text(calc, config, values, lang=lang)
    keyboard = get_calculator_form_keyboard(slug, required_keys, values, lang=lang)

    chat_id = context.user_data.get("calc_form_chat_id")
    message_id = context.user_data.get("calc_form_message_id")
    edited = False
    if chat_id is not None and message_id is not None:
        try:
            await context.bot.edit_message_text(
                chat_id=chat_id,
                message_id=message_id,
                text=form_text,
                parse_mode="HTML",
                reply_markup=keyboard,
            )
            edited = True
        except Exception as exc:
            if is_not_modified(exc):
                edited = True
            else:
                logger.info("Calculator edit-in-place failed (%s); sending a fresh form", exc)

    if not edited:
        sent = await update.message.reply_text(
            text=form_text, parse_mode="HTML", reply_markup=keyboard,
        )
        _remember_form_message(context, sent)
    return CalculatorState.SHOW_FORM


# ══════════════════════════════════════════════════════════════════
# Receive choice button → store → return to form
# ══════════════════════════════════════════════════════════════════


async def calc_receive_choice(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle choice button press (e.g., Male/Female)."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    parts = query.data.replace("calc.choice:", "").split(":", 1)
    if len(parts) != 2:
        return ConversationHandler.END

    slug, choice = parts
    key = context.user_data.get("calc_editing_key")
    values = context.user_data.get("calc_values", {})

    calc = get_calculator(slug)
    config = await _load_config_by_slug(slug)
    if not calc or not config:
        return ConversationHandler.END

    if key:
        values[key] = choice
        context.user_data["calc_values"] = values
        context.user_data.pop("calc_editing_key", None)

    # Clear any fields whose conditions are no longer met
    for inp in calc.inputs:
        if inp.key not in (key,):
            if not _is_input_required(inp, values):
                values.pop(inp.key, None)
    context.user_data["calc_values"] = values

    # Return to form with only required fields
    required_keys = _get_required_keys(calc, values)
    form_text = _format_form_text(calc, config, values, lang=lang)
    keyboard = get_calculator_form_keyboard(slug, required_keys, values, lang=lang)

    await query.edit_message_text(text=form_text, parse_mode="HTML", reply_markup=keyboard)
    _remember_form_message(context, query.message)
    return CalculatorState.SHOW_FORM


# ══════════════════════════════════════════════════════════════════
# Back to Form (from numeric-input prompt) → rebuild form, keep values
# ══════════════════════════════════════════════════════════════════


async def calc_back_to_form_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'calc.form:SLUG' — return to the form, preserving entered values."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    slug = query.data.replace("calc.form:", "", 1)
    calc = get_calculator(slug)
    config = await _load_config_by_slug(slug)
    if not calc or not config:
        await query.edit_message_text(text=t(Keys.CALC_NOT_FOUND, lang=lang))
        return ConversationHandler.END

    context.user_data["calc_slug"] = slug
    context.user_data.pop("calc_editing_key", None)
    values = context.user_data.get("calc_values", {})

    required_keys = _get_required_keys(calc, values)
    text = _format_form_text(calc, config, values, lang=lang)
    keyboard = get_calculator_form_keyboard(slug, required_keys, values, lang=lang)

    await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
    _remember_form_message(context, query.message)
    return CalculatorState.SHOW_FORM


# ══════════════════════════════════════════════════════════════════
# Calculate → show result
# ══════════════════════════════════════════════════════════════════


async def calc_do_callback(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle 'calc.do:SLUG' — validate all inputs and calculate."""
    query = update.callback_query
    if not query or not query.from_user or not query.data:
        return ConversationHandler.END

    await query.answer()
    lang = _get_user_lang(context)

    slug = query.data.replace("calc.do:", "")
    calc = get_calculator(slug)
    config = await _load_config_by_slug(slug)
    if not calc or not config:
        await query.edit_message_text(text=t(Keys.CALC_NOT_FOUND, lang=lang))
        return ConversationHandler.END

    values = context.user_data.get("calc_values", {})

    # Form shows ALL conditionally-active fields (optionals stay editable)
    required_keys = _get_required_keys(calc, values)

    # Check required inputs (respecting conditions; optionals never block)
    missing = _get_missing_keys(calc, values)
    if missing:
        input_names = {_get_input_name(inp, lang): True for inp in calc.inputs}
        name_map = {_get_input_name(inp, lang): inp.key for inp in calc.inputs}
        missing_names = [name for name, key in name_map.items() if key in missing]
        text = f"<b><u>{t(Keys.CALC_MISSING_FIELDS, lang=lang, names=', '.join(missing_names))}</u></b>"
        keyboard = get_calculator_form_keyboard(slug, required_keys, values, lang=lang)
        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        return CalculatorState.SHOW_FORM

    # Validate
    errors = _localized_error_list(calc, calc.validate(values), lang)
    if errors:
        text = _render_validation_errors(errors, lang)
        keyboard = get_calculator_form_keyboard(slug, required_keys, values, lang=lang)
        await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
        return CalculatorState.SHOW_FORM

    # Run extra validation if present (e.g. MAP DBP < SBP)
    extra_validator = getattr(calc, "extra_validate", None) or getattr(calc, "_extra_validate", None)
    if extra_validator:
        extra_errors = _localized_error_list(calc, extra_validator(values), lang)
        if extra_errors:
            text = _render_validation_errors(extra_errors, lang)
            keyboard = get_calculator_form_keyboard(slug, required_keys, values, lang=lang)
            await query.edit_message_text(text=text, parse_mode="HTML", reply_markup=keyboard)
            return CalculatorState.SHOW_FORM

    # Calculate
    await content_service.prefetch(calc.slug, lang)
    if calc.format_result:
        result_text = calc.format_result(calc, config, values, lang=lang)
    else:
        result_text = _format_result(calc, config, values, lang=lang)
    keyboard = get_calculator_result_keyboard(calc.slug, lang=lang)

    await query.edit_message_text(text=result_text, parse_mode="HTML", reply_markup=keyboard)

    # Clean up
    context.user_data.pop("calc_slug", None)
    context.user_data.pop("calc_values", None)
    context.user_data.pop("calc_editing_key", None)

    return CalculatorState.SHOW_RESULT


# ══════════════════════════════════════════════════════════════════
# Cancel / back to menu
# ══════════════════════════════════════════════════════════════════


async def calc_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    """Handle /cancel or back_to_menu — exit calculator and return to main menu."""
    lang = _get_user_lang(context)
    context.user_data.pop("calc_slug", None)
    context.user_data.pop("calc_values", None)
    context.user_data.pop("calc_editing_key", None)

    # Navigate to main menu
    query = update.callback_query
    if query:
        await query.answer()
        await query.edit_message_text(
            text=t(Keys.WELCOME_MESSAGE, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
    elif update.message:
        await update.message.reply_text(
            text=t(Keys.WELCOME_MESSAGE, lang=lang),
            parse_mode="Markdown",
            reply_markup=get_main_menu_keyboard(lang=lang),
        )
    return ConversationHandler.END


# ══════════════════════════════════════════════════════════════════
# ConversationHandler factory
# ══════════════════════════════════════════════════════════════════


def build_calculator_conversation_handler() -> ConversationHandler:
    """Create the ConversationHandler for Medical Calculators."""
    return ConversationHandler(
        entry_points=[
            CallbackQueryHandler(calculator_entry, pattern=r"^module:calculators$"),
        ],
        states={
            CalculatorState.LIST: [
                CallbackQueryHandler(calc_select_callback, pattern=r"^calc\.select:"),
                CallbackQueryHandler(calc_cancel, pattern=r"^back_to_menu$"),
            ],
            CalculatorState.SHOW_FORM: [
                CallbackQueryHandler(calc_select_callback, pattern=r"^calc\.select:"),
                CallbackQueryHandler(calc_edit_callback, pattern=r"^calc\.edit:"),
                CallbackQueryHandler(calc_do_callback, pattern=r"^calc\.do:"),
                CallbackQueryHandler(calc_list_callback, pattern=r"^calc\.list$"),
                CallbackQueryHandler(calc_cancel, pattern=r"^back_to_menu$"),
            ],
            CalculatorState.AWAIT_INPUT: [
                CallbackQueryHandler(calc_back_to_form_callback, pattern=r"^calc\.form:"),
                CallbackQueryHandler(calc_select_callback, pattern=r"^calc\.select:"),
                CallbackQueryHandler(calc_list_callback, pattern=r"^calc\.list$"),
                CallbackQueryHandler(calc_cancel, pattern=r"^back_to_menu$"),
                MessageHandler(filters.TEXT & ~filters.COMMAND, calc_receive_text),
            ],
            CalculatorState.AWAIT_CHOICE: [
                CallbackQueryHandler(calc_select_callback, pattern=r"^calc\.select:"),
                CallbackQueryHandler(calc_receive_choice, pattern=r"^calc\.choice:"),
                CallbackQueryHandler(calc_list_callback, pattern=r"^calc\.list$"),
                CallbackQueryHandler(calc_cancel, pattern=r"^back_to_menu$"),
            ],
            CalculatorState.SHOW_RESULT: [
                CallbackQueryHandler(calc_select_callback, pattern=r"^calc\.select:"),
                CallbackQueryHandler(calc_list_callback, pattern=r"^calc\.list$"),
                CallbackQueryHandler(calc_cancel, pattern=r"^back_to_menu$"),
            ],
        },
        fallbacks=[
            CommandHandler("cancel", calc_cancel),
            CallbackQueryHandler(calc_cancel, pattern=r"^back_to_menu$"),
        ],
        per_message=False,
    )
