"""Conversation states for the Medical Calculators flow."""

from enum import IntEnum


class CalculatorState(IntEnum):
    """States for the calculator conversation flow."""

    LIST = 0
    SHOW_FORM = 1
    AWAIT_INPUT = 2
    AWAIT_CHOICE = 3
    SHOW_RESULT = 4
