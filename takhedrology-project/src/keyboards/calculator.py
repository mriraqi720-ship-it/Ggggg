"""Keyboards for the Medical Calculators flow."""

from __future__ import annotations

from collections.abc import Sequence

from telegram import InlineKeyboardButton, InlineKeyboardMarkup

from src.i18n import Keys, t

FULL_ROW_LABEL_THRESHOLD = 12


def format_display_value(value: object) -> object:
    """Render a stored numeric value for display only (70.0 -> "70").

    Whole floats collapse to integers; fractional values pass through as-is.
    Non-numeric values (choice labels, strings) are returned unchanged.
    Storage, parsing, validation and formulas are never affected.
    """
    if isinstance(value, bool):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    return value


def is_long_label(label: str) -> bool:
    """Return True if a calculator label should occupy its own full-width row."""
    return len(label.strip()) > FULL_ROW_LABEL_THRESHOLD


def build_name_rows(
    items: Sequence[tuple[str, str]],
    measure_texts: Sequence[str] | None = None,
) -> list[list[InlineKeyboardButton]]:
    """Build responsive button rows from (label, callback_data) pairs.

    Labels longer than FULL_ROW_LABEL_THRESHOLD characters (measured via
    ``measure_texts`` when provided, e.g. to ignore admin status prefixes)
    each get their own full-width row; shorter labels are paired 2-per-row
    while preserving their relative order. A pending short label is kept
    open across a full-width row so it can pair with the next short label.
    """
    measures = measure_texts if measure_texts is not None else [label for label, _ in items]
    rows: list[list[InlineKeyboardButton]] = []
    pending: list[InlineKeyboardButton] = []
    for (label, callback_data), measure in zip(items, measures, strict=True):
        button = InlineKeyboardButton(text=label, callback_data=callback_data)
        if is_long_label(measure):
            rows.append([button])
        else:
            pending.append(button)
            if len(pending) == 2:
                rows.append(pending)
                pending = []
    if pending:
        rows.append(pending)
    return rows


def get_calculator_list_keyboard(
    calculators: list[dict],
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the calculator selection list.

    Long display names get their own full-width row; short names are laid
    out in a 2-per-row grid.

    Each calculator dict: {"slug": str, "name": str, "description": str}
    """
    items = [
        (calc["name"], f"calc.select:{calc['slug']}")
        for calc in calculators
    ]
    keyboard = build_name_rows(items)
    keyboard.append([
        InlineKeyboardButton(text=t(Keys.CALC_BTN_BACK_TO_MENU, lang=lang), callback_data="back_to_menu"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_calculator_form_keyboard(
    slug: str,
    input_keys: list[str],
    values: dict[str, str | None],
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the calculator input form keyboard.

    Shows each input field as an editable button (shows current value or
    'Tap to enter'), plus Calculate / Back buttons.
    """
    from src.calculators.registry import get_calculator

    calc = get_calculator(slug)
    keyboard: list[list[InlineKeyboardButton]] = []
    for key in input_keys:
        val = values.get(key)
        inp = calc.get_input(key) if calc else None
        if inp:
            from src.i18n import t as _t
            name = _t(inp.name_key, lang=lang) if inp.name_key else inp.name
            if getattr(inp, "optional", False):
                name += f" {_t(Keys.CALC_INPUT_OPTIONAL, lang=lang)}"
        else:
            name = key
        label = (
            f"{name}: {format_display_value(val)}"
            if val
            else f"{name}: {t(Keys.CALC_TAP_TO_ENTER, lang=lang)}"
        )
        keyboard.append([
            InlineKeyboardButton(
                text=label,
                callback_data=f"calc.edit:{slug}:{key}",
            ),
        ])
    keyboard.append([
        InlineKeyboardButton(text=t(Keys.CALC_BTN_CALCULATE, lang=lang), callback_data=f"calc.do:{slug}"),
    ])
    keyboard.append([
        InlineKeyboardButton(text=t(Keys.CALC_BTN_BACK_TO_LIST, lang=lang), callback_data="calc.list"),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_calculator_input_keyboard(
    slug: str,
    choices: list[str] | None = None,
    choice_keys: dict[str, str] | None = None,
    lang: str | None = None,
) -> InlineKeyboardMarkup | None:
    """Build keyboard for a calculator input step.

    For choice inputs (like sex), show buttons with translated text.
    For numeric inputs, return None (user types the value).
    """
    if not choices:
        return None

    items = []
    for choice in choices:
        display_text = choice
        if choice_keys and choice in choice_keys:
            display_text = t(choice_keys[choice], lang=lang)
        items.append((display_text, f"calc.choice:{slug}:{choice}"))
    keyboard = build_name_rows(items)
    keyboard.append([
        InlineKeyboardButton(
            text=t(Keys.CALC_BTN_BACK_TO_LIST, lang=lang),
            callback_data="calc.list",
        ),
    ])
    return InlineKeyboardMarkup(keyboard)


def get_calculator_prompt_keyboard(
    slug: str,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build the Back to Form / Calculator List keyboard shown while a
    numeric value is being typed."""
    return InlineKeyboardMarkup([[
        InlineKeyboardButton(
            text=t(Keys.CALC_BTN_BACK_TO_FORM, lang=lang),
            callback_data=f"calc.form:{slug}",
        ),
        InlineKeyboardButton(
            text=t(Keys.CALC_BTN_BACK_TO_LIST, lang=lang),
            callback_data="calc.list",
        ),
    ]])


def get_calculator_result_keyboard(
    slug: str,
    lang: str | None = None,
) -> InlineKeyboardMarkup:
    """Build keyboard shown with calculation result."""
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                text=t(Keys.CALC_BTN_RECALCULATE, lang=lang),
                callback_data=f"calc.select:{slug}",
            ),
        ],
        [
            InlineKeyboardButton(
                text=t(Keys.CALC_BTN_BACK_TO_LIST, lang=lang),
                callback_data="calc.list",
            ),
        ],
        [
            InlineKeyboardButton(text=t(Keys.CALC_BTN_BACK_TO_MENU, lang=lang), callback_data="back_to_menu"),
        ],
    ])
