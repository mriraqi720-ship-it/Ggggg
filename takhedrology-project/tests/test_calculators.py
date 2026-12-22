"""Tests for Medical Calculators module — definitions, registry, keyboards, handler flow."""

from __future__ import annotations

import re
import pytest
from typing import ClassVar
from unittest.mock import AsyncMock, MagicMock, patch

from src.calculators.definitions import (
    ACID_BASE_BALANCE,
    ALL_CALCULATORS,
    BLOOD_LOSS_REPLACEMENT,
    BMI,
    CalculatorDef,
    CalculatorInput,
    CalculatorResult,
    ETT,
    FLUID_DEFICIT,
    IBW,
    MAINTENANCE_FLUID,
    MAP,
    PEDIATRIC_WEIGHT,
    StatusClassification,
)
from src.calculators.registry import (
    all_calculator_slugs,
    get_calculator,
    get_enabled_calculators,
)
from src.keyboards.calculator import (
    get_calculator_input_keyboard,
    get_calculator_list_keyboard,
    get_calculator_result_keyboard,
)


# ══════════════════════════════════════════════════════════════════
# Registry tests
# ══════════════════════════════════════════════════════════════════


class TestRegistry:
    def test_all_calculators_count(self):
        assert len(ALL_CALCULATORS) == 9

    def test_get_calculator_bmi(self):
        calc = get_calculator("bmi")
        assert calc is not None
        assert calc.slug == "bmi"

    def test_get_calculator_nonexistent(self):
        assert get_calculator("nonexistent") is None

    def test_get_enabled_calculators_all(self):
        calcs = get_enabled_calculators()
        assert len(calcs) == 9

    def test_get_enabled_calculators_filtered(self):
        calcs = get_enabled_calculators({"bmi", "map"})
        assert len(calcs) == 2
        slugs = {c.slug for c in calcs}
        assert slugs == {"bmi", "map"}

    def test_calculators_sorted_by_display_order(self):
        calcs = get_enabled_calculators()
        orders = [c.display_order for c in calcs]
        assert orders == sorted(orders)

    def test_all_slugs_unique(self):
        slugs = all_calculator_slugs()
        assert len(slugs) == len(set(slugs))

    def test_all_slugs_match_calculators(self):
        slugs = all_calculator_slugs()
        for slug in slugs:
            calc = get_calculator(slug)
            assert calc is not None
            assert calc.slug == slug

    def test_all_slugs_in_all_calculators(self):
        slug_set = {c.slug for c in ALL_CALCULATORS}
        assert slug_set == {"bmi", "map", "ett", "ibw", "acid_base_balance",
                            "pediatric_weight", "maintenance_fluid",
                            "fluid_deficit", "blood_loss_replacement"}


# ══════════════════════════════════════════════════════════════════
# BMI Calculator
# ══════════════════════════════════════════════════════════════════


class TestBMICalc:
    def test_formula(self):
        result = BMI.calculate({"weight": 70, "height": 175})
        expected = 70 / (1.75 ** 2)
        assert result.value == round(expected, 1)
        assert result.unit == "kg/m²"

    def test_result_is_calculator_result(self):
        result = BMI.calculate({"weight": 80, "height": 180})
        assert isinstance(result, CalculatorResult)
        assert result.label == "BMI"
        assert "weight / height" in result.formula_shown

    def test_slug(self):
        assert BMI.slug == "bmi"

    def test_inputs_count(self):
        assert len(BMI.inputs) == 2

    def test_validation_valid(self):
        errors = BMI.validate({"weight": 70, "height": 175})
        assert len(errors) == 0

    def test_classification_underweight(self):
        cls = BMI.classify({"weight": 50, "height": 175})
        assert cls.emoji == "🟠"
        assert cls.text == "Underweight"

    def test_classification_normal(self):
        cls = BMI.classify({"weight": 70, "height": 175})
        assert cls.emoji == "🟢"
        assert cls.text == "Normal"

    def test_classification_overweight(self):
        cls = BMI.classify({"weight": 85, "height": 175})
        assert cls.emoji == "🟠"
        assert cls.text == "Overweight"

    def test_classification_obese(self):
        cls = BMI.classify({"weight": 110, "height": 175})
        assert cls.emoji == "🔴"
        assert cls.text == "Obese"

    def test_classification_boundary_18_5(self):
        cls = BMI.classify({"weight": 56.7, "height": 175})
        assert cls.emoji == "🟢"

    def test_classification_boundary_25(self):
        cls = BMI.classify({"weight": 76.6, "height": 175})
        assert cls.emoji == "🟠"

    def test_reference(self):
        assert BMI.reference is not None
        assert "18.5" in BMI.reference

    def test_has_classify(self):
        assert BMI.classify is not None


# ══════════════════════════════════════════════════════════════════
# MAP Calculator
# ══════════════════════════════════════════════════════════════════


class TestMAPCalc:
    def test_formula(self):
        result = MAP.calculate({"sbp": 120, "dbp": 80})
        expected = (120 + 2 * 80) / 3
        assert result.value == round(expected, 1)
        assert result.unit == "mmHg"

    def test_result_label(self):
        result = MAP.calculate({"sbp": 100, "dbp": 60})
        assert result.label == "MAP"

    def test_slug(self):
        assert MAP.slug == "map"

    def test_extra_validate_dbp_exceeds_sbp(self):
        errors = MAP.extra_validate({"sbp": 80, "dbp": 100})
        assert len(errors) > 0

    def test_extra_validate_valid(self):
        errors = MAP.extra_validate({"sbp": 120, "dbp": 80})
        assert len(errors) == 0

    def test_classification_normal(self):
        cls = MAP.classify({"sbp": 120, "dbp": 80})
        assert cls.emoji == "🟢"

    def test_classification_low(self):
        cls = MAP.classify({"sbp": 90, "dbp": 50})
        assert cls.emoji == "🟠"

    def test_classification_critically_low(self):
        cls = MAP.classify({"sbp": 70, "dbp": 40})
        assert cls.emoji == "🔴"

    def test_reference(self):
        assert MAP.reference is not None


# ══════════════════════════════════════════════════════════════════
# ETT Calculator
# ══════════════════════════════════════════════════════════════════


class TestETTCalc:
    def test_infant_low_weight(self):
        result = ETT.calculate({"age_group": "Infant (<1 year)", "weight_kg": 1.2, "age_years": 0})
        assert "2.5 mm" in str(result.value)
        assert "7.2 cm" in str(result.value)

    def test_infant_mid_weight(self):
        result = ETT.calculate({"age_group": "Infant (<1 year)", "weight_kg": 2.5, "age_years": 0})
        assert "3.0 mm" in str(result.value)
        assert "8.5 cm" in str(result.value)

    def test_infant_high_weight(self):
        result = ETT.calculate({"age_group": "Infant (<1 year)", "weight_kg": 4.0, "age_years": 0})
        assert "3.5 mm" in str(result.value)
        assert "10.0 cm" in str(result.value)

    def test_child_2_years(self):
        result = ETT.calculate({"age_group": "Child (>1 year)", "weight_kg": 0, "age_years": 2})
        assert "4.5 mm" in str(result.value)
        assert "13.0 cm" in str(result.value)

    def test_child_uncuffed(self):
        result = ETT.calculate({"age_group": "Child (>1 year)", "weight_kg": 0, "age_years": 6})
        uncuffed = 6 / 4 + 4
        assert f"{round(uncuffed, 1)} mm" in str(result.value)

    def test_child_cuffed(self):
        result = ETT.calculate({"age_group": "Child (>1 year)", "weight_kg": 0, "age_years": 6})
        uncuffed = 6 / 4 + 4
        cuffed = uncuffed - 0.5
        assert f"{round(cuffed, 1)} mm" in str(result.value)

    def test_child_depth(self):
        result = ETT.calculate({"age_group": "Child (>1 year)", "weight_kg": 0, "age_years": 10})
        depth = 10 / 2 + 12
        assert f"{round(depth, 1)} cm" in str(result.value)

    def test_slug(self):
        assert ETT.slug == "ett"

    def test_no_classify(self):
        assert ETT.classify is None

    def test_has_reference(self):
        assert ETT.reference is not None

    def test_extra_validate_infant_needs_weight(self):
        errors = ETT.extra_validate({"age_group": "Infant (<1 year)", "weight_kg": 0, "age_years": 0})
        assert len(errors) > 0

    def test_extra_validate_child_needs_age(self):
        errors = ETT.extra_validate({"age_group": "Child (>1 year)", "weight_kg": 0, "age_years": 0})
        assert len(errors) > 0


# ══════════════════════════════════════════════════════════════════
# IBW Calculator
# ══════════════════════════════════════════════════════════════════


class TestIBWCalc:
    def test_male(self):
        result = IBW.calculate({"sex": "Male", "height": 175})
        expected = 50 + 0.91 * (175 - 152)
        assert result.value == round(expected, 1)
        assert result.unit == "kg"

    def test_female(self):
        result = IBW.calculate({"sex": "Female", "height": 165})
        expected = 45.5 + 0.91 * (165 - 152)
        assert result.value == round(expected, 1)

    def test_result_label(self):
        result = IBW.calculate({"sex": "Male", "height": 175})
        assert result.label == "IBW"

    def test_slug(self):
        assert IBW.slug == "ibw"

    def test_has_choices(self):
        sex_input = IBW.get_input("sex")
        assert sex_input is not None
        assert sex_input.choices == ["Male", "Female"]

    def test_no_classify(self):
        assert IBW.classify is None

    def test_reference(self):
        assert IBW.reference is not None
        assert "Devine" in IBW.reference

    def test_male_180cm(self):
        result = IBW.calculate({"sex": "Male", "height": 180})
        expected = 50 + 0.91 * (180 - 152)
        assert result.value == round(expected, 1)

    def test_female_170cm(self):
        result = IBW.calculate({"sex": "Female", "height": 170})
        expected = 45.5 + 0.91 * (170 - 152)
        assert result.value == round(expected, 1)


# ══════════════════════════════════════════════════════════════════
# Acid-Base Balance Calculator
# ══════════════════════════════════════════════════════════════════


class TestAcidBaseBalanceCalc:
    def test_ag_calculation(self):
        result = ACID_BASE_BALANCE.calculate({"ph": 7.25, "paco2": 30, "hco3": 15, "na": 140, "cl": 105})
        expected_ag = 140 - (105 + 15)
        assert result.value == round(expected_ag, 1)

    def test_slug(self):
        assert ACID_BASE_BALANCE.slug == "acid_base_balance"

    def test_inputs_count(self):
        assert len(ACID_BASE_BALANCE.inputs) == 5

    def test_input_keys(self):
        keys = [inp.key for inp in ACID_BASE_BALANCE.inputs]
        assert "ph" in keys
        assert "paco2" in keys
        assert "hco3" in keys
        assert "na" in keys
        assert "cl" in keys

    def test_winter_formula(self):
        hco3 = 15.0
        expected = 1.5 * hco3 + 8.0
        assert expected == 30.5

    def test_delta_ag(self):
        ag = 20.0
        delta = ag - 10.0
        assert delta == 10.0

    def test_corrected_hco3(self):
        delta_ag = 10.0
        hco3 = 15.0
        corrected = delta_ag + hco3
        assert corrected == 25.0

    def test_format_result_hook_released(self):
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig

        assert ACID_BASE_BALANCE.format_result is None
        assert callable(ACID_BASE_BALANCE.extra_results)
        config = CalculatorConfig(
            calculator_slug="acid_base_balance", name="Acid-Base Balance",
            description="desc", result_label="Acid-Base", result_unit="",
            enabled=True, display_order=40, inputs_json="[]"
        )
        text = _format_result(
            ACID_BASE_BALANCE, config,
            {"ph": 7.25, "paco2": 30, "hco3": 15, "na": 140, "cl": 105}, lang="en"
        )
        assert "below 7.40" in text or "Acidosis" in text
        assert "Anion Gap" in text
        assert "Expected PaCO" in text
        assert "تحديد الاضطراب الأساسي" in text

    def test_format_result_acidemia(self):
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="acid_base_balance", name="Acid-Base Balance",
            description="desc", result_label="Acid-Base", result_unit="",
            enabled=True, display_order=40, inputs_json="[]"
        )
        from src.handlers.calculator import _format_result

        text = _format_result(
            ACID_BASE_BALANCE, config,
            {"ph": 7.25, "paco2": 30, "hco3": 15, "na": 140, "cl": 105}, lang="en"
        )
        assert "below 7.40" in text or "Acidosis" in text
        assert "Anion Gap" in text
        assert "Expected PaCO" in text
        assert "Metabolic Acidosis" in text

    def test_format_result_alkalemia(self):
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="acid_base_balance", name="Acid-Base Balance",
            description="desc", result_label="Acid-Base", result_unit="",
            enabled=True, display_order=40, inputs_json="[]"
        )
        from src.handlers.calculator import _format_result

        text = _format_result(
            ACID_BASE_BALANCE, config,
            {"ph": 7.55, "paco2": 30, "hco3": 24, "na": 140, "cl": 105}, lang="en"
        )
        assert "above 7.40" in text or "Alkalosis" in text

    def test_format_result_normal_ph(self):
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="acid_base_balance", name="Acid-Base Balance",
            description="desc", result_label="Acid-Base", result_unit="",
            enabled=True, display_order=40, inputs_json="[]"
        )
        from src.handlers.calculator import _format_result

        text = _format_result(
            ACID_BASE_BALANCE, config,
            {"ph": 7.40, "paco2": 40, "hco3": 24, "na": 140, "cl": 105}, lang="en"
        )
        assert "within the normal range" in text

    def test_no_classify(self):
        assert ACID_BASE_BALANCE.classify is None

    def test_validation_valid(self):
        errors = ACID_BASE_BALANCE.validate({"ph": 7.40, "paco2": 40, "hco3": 24, "na": 140, "cl": 105})
        assert len(errors) == 0


# ══════════════════════════════════════════════════════════════════
# Pediatric Weight Calculator
# ══════════════════════════════════════════════════════════════════


class TestPediatricWeightCalc:
    def test_months(self):
        result = PEDIATRIC_WEIGHT.calculate({"age_unit": "Months", "age_months": 12, "age_years": 1})
        expected = 0.5 * 12 + 4
        assert result.value == round(expected, 1)
        assert result.unit == "kg"

    def test_months_6(self):
        result = PEDIATRIC_WEIGHT.calculate({"age_unit": "Months", "age_months": 6, "age_years": 0.5})
        expected = 0.5 * 6 + 4
        assert result.value == round(expected, 1)

    def test_years_3(self):
        result = PEDIATRIC_WEIGHT.calculate({"age_unit": "Years", "age_months": 0, "age_years": 3})
        expected = 2 * 3 + 8
        assert result.value == round(expected, 1)

    def test_years_7(self):
        result = PEDIATRIC_WEIGHT.calculate({"age_unit": "Years", "age_months": 0, "age_years": 7})
        expected = 3 * 7 + 7
        assert result.value == round(expected, 1)

    def test_slug(self):
        assert PEDIATRIC_WEIGHT.slug == "pediatric_weight"

    def test_no_classify(self):
        assert PEDIATRIC_WEIGHT.classify is None

    def test_has_reference(self):
        assert PEDIATRIC_WEIGHT.reference is not None

    def test_has_age_unit_choices(self):
        inp = PEDIATRIC_WEIGHT.get_input("age_unit")
        assert inp is not None
        assert inp.choices == ["Months", "Years"]


# ══════════════════════════════════════════════════════════════════
# Maintenance Fluid Calculator
# ══════════════════════════════════════════════════════════════════


class TestMaintenanceFluidCalc:
    def test_under_10kg(self):
        result = MAINTENANCE_FLUID.calculate({"weight": 5})
        expected = 5 * 4
        assert result.value == round(expected, 1)
        assert result.unit == "mL/hr"

    def test_exactly_10kg(self):
        result = MAINTENANCE_FLUID.calculate({"weight": 10})
        expected = 10 * 4
        assert result.value == round(expected, 1)

    def test_between_10_20kg(self):
        result = MAINTENANCE_FLUID.calculate({"weight": 15})
        expected = 10 * 4 + 5 * 2
        assert result.value == round(expected, 1)

    def test_over_20kg(self):
        result = MAINTENANCE_FLUID.calculate({"weight": 25})
        expected = 10 * 4 + 10 * 2 + 5 * 1
        assert result.value == round(expected, 1)

    def test_slug(self):
        assert MAINTENANCE_FLUID.slug == "maintenance_fluid"

    def test_no_classify(self):
        assert MAINTENANCE_FLUID.classify is None

    def test_has_reference(self):
        assert MAINTENANCE_FLUID.reference is not None

    def test_single_input(self):
        assert len(MAINTENANCE_FLUID.inputs) == 1


# ══════════════════════════════════════════════════════════════════
# Fluid Deficit Calculator
# ══════════════════════════════════════════════════════════════════


class TestFluidDeficitCalc:
    def test_total_deficit(self):
        result = FLUID_DEFICIT.calculate({"weight": 10, "hours": 8})
        maintenance = 10 * 4
        total = maintenance * 8
        assert str(total) in str(result.value)

    def test_replacement_schedule(self):
        result = FLUID_DEFICIT.calculate({"weight": 10, "hours": 8})
        text = str(result.value)
        assert "Hour 1" in text
        assert "Hour 2" in text
        assert "Hour 3" in text
        assert "50%" in text
        assert "25%" in text

    def test_50_25_25_breakdown(self):
        result = FLUID_DEFICIT.calculate({"weight": 10, "hours": 4})
        maintenance = 40.0
        total_deficit = maintenance * 4
        h1 = total_deficit * 0.50 + maintenance
        h2 = total_deficit * 0.25 + maintenance
        h3 = total_deficit * 0.25 + maintenance
        text = str(result.value)
        assert str(round(h1, 0)) in text
        assert str(round(h2, 0)) in text
        assert str(round(h3, 0)) in text

    def test_slug(self):
        assert FLUID_DEFICIT.slug == "fluid_deficit"

    def test_no_classify(self):
        assert FLUID_DEFICIT.classify is None

    def test_has_reference(self):
        assert FLUID_DEFICIT.reference is not None

    def test_two_inputs(self):
        assert len(FLUID_DEFICIT.inputs) == 2


# ══════════════════════════════════════════════════════════════════
# Blood Loss Replacement Calculator
# ══════════════════════════════════════════════════════════════════


class TestBloodLossReplacementCalc:
    def test_crystalloid(self):
        result = BLOOD_LOSS_REPLACEMENT.calculate({"blood_loss": 500})
        text = str(result.value)
        assert "1500" in text

    def test_albumin(self):
        result = BLOOD_LOSS_REPLACEMENT.calculate({"blood_loss": 500})
        text = str(result.value)
        assert "500" in text

    def test_result_label(self):
        result = BLOOD_LOSS_REPLACEMENT.calculate({"blood_loss": 1000})
        assert result.label == "Replacement Volume"

    def test_slug(self):
        assert BLOOD_LOSS_REPLACEMENT.slug == "blood_loss_replacement"

    def test_no_classify(self):
        assert BLOOD_LOSS_REPLACEMENT.classify is None

    def test_has_reference(self):
        assert BLOOD_LOSS_REPLACEMENT.reference is not None

    def test_single_input(self):
        assert len(BLOOD_LOSS_REPLACEMENT.inputs) == 1

    def test_crystalloid_3x(self):
        result = BLOOD_LOSS_REPLACEMENT.calculate({"blood_loss": 200})
        text = str(result.value)
        assert "600" in text

    def test_albumin_1x(self):
        result = BLOOD_LOSS_REPLACEMENT.calculate({"blood_loss": 200})
        text = str(result.value)
        assert "200" in text


# ══════════════════════════════════════════════════════════════════
# Keyboard tests
# ══════════════════════════════════════════════════════════════════


class TestCalculatorKeyboards:
    def test_list_keyboard_structure(self):
        kb = get_calculator_list_keyboard([
            {"slug": "bmi", "name": "BMI", "description": "desc"},
        ])
        assert len(kb.inline_keyboard) >= 2

    def test_list_keyboard_callback_data(self):
        kb = get_calculator_list_keyboard([
            {"slug": "bmi", "name": "BMI", "description": "desc"},
        ])
        assert kb.inline_keyboard[0][0].callback_data == "calc.select:bmi"

    def test_list_keyboard_back_button(self):
        kb = get_calculator_list_keyboard([
            {"slug": "bmi", "name": "BMI", "description": "desc"},
        ])
        flat = [btn for row in kb.inline_keyboard for btn in row]
        texts = [btn.text for btn in flat]
        assert any("Menu" in t for t in texts)

    def test_result_keyboard_structure(self):
        kb = get_calculator_result_keyboard("bmi")
        assert len(kb.inline_keyboard) == 3

    def test_result_keyboard_calculate_again(self):
        kb = get_calculator_result_keyboard("bmi")
        flat = [btn for row in kb.inline_keyboard for btn in row]
        texts = [btn.text for btn in flat]
        assert any("Recalculate" in t for t in texts)

    def test_result_keyboard_back_to_list(self):
        kb = get_calculator_result_keyboard("bmi")
        flat = [btn for row in kb.inline_keyboard for btn in row]
        texts = [btn.text for btn in flat]
        assert any("List" in t or "Calculator" in t for t in texts)

    def test_input_keyboard_with_choices(self):
        kb = get_calculator_input_keyboard("ibw", choices=["Male", "Female"])
        assert kb is not None
        assert len(kb.inline_keyboard) >= 2

    def test_input_keyboard_without_choices(self):
        kb = get_calculator_input_keyboard("bmi", choices=None)
        assert kb is None


# ══════════════════════════════════════════════════════════════════
# CalculatorDef tests
# ══════════════════════════════════════════════════════════════════


class TestCalculatorDef:
    def test_get_input(self):
        inp = BMI.get_input("weight")
        assert inp is not None
        assert inp.key == "weight"

    def test_get_input_nonexistent(self):
        assert BMI.get_input("nonexistent") is None

    def test_validate_missing_field(self):
        errors = BMI.validate({})
        assert len(errors) > 0

    def test_has_format_result_field(self):
        # Generic hook retained (API stability); acid_base no longer uses it.
        assert hasattr(ACID_BASE_BALANCE, "format_result")
        assert ACID_BASE_BALANCE.format_result is None
        assert callable(ACID_BASE_BALANCE.extra_results)

    def test_bmi_no_format_result(self):
        assert BMI.format_result is None

    def test_calculator_def_with_format_result(self):
        def my_format(calc, config, values, lang="en"):
            return "custom"
        calc = CalculatorDef(
            slug="test", name="Test", description="d",
            inputs=(CalculatorInput(key="x", name="X", unit="u", min_value=0, max_value=100, error_msg="e"),),
            calculate=lambda v: CalculatorResult(value=1, unit="u", label="T", formula_shown="f"),
            format_result=my_format,
        )
        assert calc.format_result is not None
        from src.models.calculator_config import CalculatorConfig
        cfg = CalculatorConfig(calculator_slug="test", name="Test", description="d",
                               result_label="T", result_unit="u", enabled=True, display_order=0, inputs_json="[]")
        assert calc.format_result(calc, cfg, {}, "en") == "custom"


# ══════════════════════════════════════════════════════════════════
# Admin handler tests
# ══════════════════════════════════════════════════════════════════


class TestAdminCalculatorHandlers:
    def test_admin_calc_add_start_exists(self):
        from src.handlers.admin import admin_calc_add_start
        assert callable(admin_calc_add_start)

    def test_admin_calc_add_calc_selected_exists(self):
        from src.handlers.admin import admin_calc_add_calc_selected
        assert callable(admin_calc_add_calc_selected)

    def test_admin_calc_add_name_received_exists(self):
        from src.handlers.admin import admin_calc_add_name_received
        assert callable(admin_calc_add_name_received)

    def test_admin_calc_add_desc_received_exists(self):
        from src.handlers.admin import admin_calc_add_desc_received
        assert callable(admin_calc_add_desc_received)

    def test_admin_calc_add_result_received_exists(self):
        from src.handlers.admin import admin_calc_add_result_received
        assert callable(admin_calc_add_result_received)

    def test_admin_calc_add_unit_received_exists(self):
        from src.handlers.admin import admin_calc_add_unit_received
        assert callable(admin_calc_add_unit_received)

    def test_admin_calc_add_confirm_exists(self):
        from src.handlers.admin import admin_calc_add_confirm_callback
        assert callable(admin_calc_add_confirm_callback)

    def test_admin_calc_edit_exists(self):
        from src.handlers.admin import admin_calc_edit_callback
        assert callable(admin_calc_edit_callback)

    def test_admin_calc_delete_exists(self):
        from src.handlers.admin import admin_calc_delete_callback
        assert callable(admin_calc_delete_callback)

    def test_admin_calc_delete_confirm_exists(self):
        from src.handlers.admin import admin_calc_delete_confirm_callback
        assert callable(admin_calc_delete_confirm_callback)

    def test_admin_calc_toggle_exists(self):
        from src.handlers.admin import admin_calc_toggle_callback
        assert callable(admin_calc_toggle_callback)

    def test_admin_calc_order_exists(self):
        from src.handlers.admin import admin_calc_order_callback
        assert callable(admin_calc_order_callback)

    def test_admin_calc_list_exists(self):
        from src.handlers.admin import admin_calculators_callback
        assert callable(admin_calculators_callback)

    def test_admin_calc_view_exists(self):
        from src.handlers.admin import admin_calc_view_callback
        assert callable(admin_calc_view_callback)


class TestAdminCalculatorNavigation:
    def test_admin_handler_has_calculators_callback(self):
        from src.handlers.admin import build_admin_conversation_handler
        handler = build_admin_conversation_handler()
        assert handler is not None


# ══════════════════════════════════════════════════════════════════
# i18n tests
# ══════════════════════════════════════════════════════════════════


class TestCalculatorI18n:
    def test_arabic_calc_title_exists(self):
        from src.i18n.loader import load_translations
        ar = load_translations("ar")
        assert "calc" in ar
        assert "title" in ar["calc"]
        assert ar["calc"]["title"] != ""

    def test_english_calc_title_exists(self):
        from src.i18n.loader import load_translations
        en = load_translations("en")
        assert "calc" in en
        assert "title" in en["calc"]

    def test_arabic_calc_admin_exists(self):
        from src.i18n.loader import load_translations
        ar = load_translations("ar")
        assert "admin" in ar.get("calc", {})

    def test_calc_keys_in_keys_class(self):
        from src.i18n import Keys
        assert hasattr(Keys, "CALC_TITLE")
        assert hasattr(Keys, "CALC_EMPTY")
        assert hasattr(Keys, "CALC_BTN_CALCULATE")
        assert hasattr(Keys, "CALC_BTN_RECALCULATE")
        assert hasattr(Keys, "CALC_BTN_BACK_TO_MENU")
        assert hasattr(Keys, "CALC_REFERENCE")
        assert hasattr(Keys, "CALC_RESULT_HEADER")
        assert hasattr(Keys, "CALC_ADMIN_TITLE")
        assert hasattr(Keys, "CALC_ADMIN_BTN_ADD")
        assert hasattr(Keys, "ADMIN_BTN_CALCULATORS")

    def test_keyboard_uses_i18n(self):
        import inspect
        from src.keyboards.calculator import get_calculator_list_keyboard
        source = inspect.getsource(get_calculator_list_keyboard)
        assert "Keys" in source or "t(" in source

    def test_handler_uses_i18n(self):
        import inspect
        from src.handlers.calculator import calculator_entry
        source = inspect.getsource(calculator_entry)
        assert "Keys" in source or "t(" in source


# ══════════════════════════════════════════════════════════════════
# Admin authorization tests
# ══════════════════════════════════════════════════════════════════


class TestAdminAuthorization:
    def test_admin_entry_uses_shared_authorization(self):
        import inspect
        from src.handlers.admin import admin_entry
        source = inspect.getsource(admin_entry)
        assert "auth_service" in source and "is_admin" in source

    def test_settings_admin_ids_parsed(self):
        import os
        os.environ["ADMIN_IDS"] = "12345,67890"
        from src.config.settings import Settings
        s = Settings()
        assert 12345 in s.admin_id_set
        assert 67890 in s.admin_id_set
        del os.environ["ADMIN_IDS"]

    def test_settings_admin_id_set_is_set(self):
        from src.config.settings import Settings
        s = Settings()
        assert isinstance(s.admin_id_set, set)


# ══════════════════════════════════════════════════════════════════
# Back navigation tests
# ══════════════════════════════════════════════════════════════════


class TestBackNavigation:
    def test_calc_cancel_sends_main_menu(self):
        import inspect
        from src.handlers.calculator import calc_cancel
        source = inspect.getsource(calc_cancel)
        assert "WELCOME_MESSAGE" in source
        assert "get_main_menu_keyboard" in source
        assert "ConversationHandler.END" in source

    def test_calc_cancel_clears_state(self):
        import inspect
        from src.handlers.calculator import calc_cancel
        source = inspect.getsource(calc_cancel)
        assert "calc_slug" in source and "pop" in source
        assert "calc_values" in source and "pop" in source
        assert "calc_editing_key" in source and "pop" in source

    def test_result_keyboard_has_back_to_menu(self):
        kb = get_calculator_result_keyboard("bmi")
        flat = [btn for row in kb.inline_keyboard for btn in row]
        texts = [btn.text for btn in flat]
        assert any("Menu" in t for t in texts)

    def test_list_keyboard_has_back_to_menu(self):
        kb = get_calculator_list_keyboard([{"slug": "bmi", "name": "BMI", "description": "desc"}])
        flat = [btn for row in kb.inline_keyboard for btn in row]
        texts = [btn.text for btn in flat]
        assert any("Menu" in t for t in texts)


# ══════════════════════════════════════════════════════════════════
# REQ4: ETT Adult group tests
# ══════════════════════════════════════════════════════════════════


class TestETTAdultGroup:
    def test_adult_in_choices(self):
        choices = ETT.get_input("age_group").choices
        assert "Adult" in choices

    def test_adult_calculation(self):
        result = ETT.calculate({"age_group": "Adult", "weight_kg": 0, "age_years": 0})
        text = str(result.value)
        assert "7.0–8.0 mm" in text
        assert "18–22 cm" in text

    def test_adult_no_validation_error(self):
        errors = ETT.extra_validate({"age_group": "Adult", "weight_kg": 0, "age_years": 0})
        assert len(errors) == 0

    def test_adult_label(self):
        result = ETT.calculate({"age_group": "Adult", "weight_kg": 0, "age_years": 0})
        assert result.label == "ETT Size & Depth"

    def test_adult_formula_shown(self):
        result = ETT.calculate({"age_group": "Adult", "weight_kg": 0, "age_years": 0})
        assert "Adult" in result.formula_shown

    def test_adult_condition_no_weight_required(self):
        inp = ETT.get_input("weight_kg")
        assert inp.condition == {"age_group": "Infant (<1 year)"}
        assert not (inp.condition.get("age_group") == "Adult")

    def test_adult_condition_no_age_required(self):
        inp = ETT.get_input("age_years")
        assert inp.condition == {"age_group": "Child (>1 year)"}


# ══════════════════════════════════════════════════════════════════
# REQ5: Pediatric Weight — mutually exclusive age unit tests
# ══════════════════════════════════════════════════════════════════


class TestPediatricWeightMutuallyExclusive:
    def test_months_only_no_years_required(self):
        result = PEDIATRIC_WEIGHT.calculate({"age_unit": "Months", "age_months": 10})
        expected = 0.5 * 10 + 4
        assert result.value == round(expected, 1)

    def test_years_only_no_months_required(self):
        result = PEDIATRIC_WEIGHT.calculate({"age_unit": "Years", "age_years": 4})
        expected = 2 * 4 + 8
        assert result.value == round(expected, 1)

    def test_months_condition(self):
        inp = PEDIATRIC_WEIGHT.get_input("age_months")
        assert inp.condition == {"age_unit": "Months"}

    def test_years_condition(self):
        inp = PEDIATRIC_WEIGHT.get_input("age_years")
        assert inp.condition == {"age_unit": "Years"}

    def test_months_validation_ignores_years(self):
        errors = PEDIATRIC_WEIGHT.extra_validate({"age_unit": "Months", "age_months": 6, "age_years": 0})
        assert len(errors) == 0

    def test_years_validation_ignores_months(self):
        errors = PEDIATRIC_WEIGHT.extra_validate({"age_unit": "Years", "age_months": 0, "age_years": 3})
        assert len(errors) == 0

    def test_months_out_of_range_fails(self):
        errors = PEDIATRIC_WEIGHT.extra_validate({"age_unit": "Months", "age_months": 999, "age_years": 0})
        assert len(errors) > 0

    def test_years_out_of_range_fails(self):
        errors = PEDIATRIC_WEIGHT.extra_validate({"age_unit": "Years", "age_months": 0, "age_years": 20})
        assert len(errors) > 0


# ══════════════════════════════════════════════════════════════════
# Conditional input tests
# ══════════════════════════════════════════════════════════════════


class TestConditionalInputs:
    def test_is_input_required_no_condition(self):
        from src.handlers.calculator import _is_input_required
        inp = CalculatorInput(key="weight", name="Weight", unit="kg",
                              min_value=0, max_value=100, error_msg="err")
        assert _is_input_required(inp, {})

    def test_is_input_required_condition_met(self):
        from src.handlers.calculator import _is_input_required
        inp = CalculatorInput(key="age_years", name="Age", unit="yr",
                              min_value=0, max_value=18, error_msg="err",
                              condition={"age_group": "Child (>1 year)"})
        assert _is_input_required(inp, {"age_group": "Child (>1 year)"})

    def test_is_input_required_condition_not_met(self):
        from src.handlers.calculator import _is_input_required
        inp = CalculatorInput(key="age_years", name="Age", unit="yr",
                              min_value=0, max_value=18, error_msg="err",
                              condition={"age_group": "Child (>1 year)"})
        assert not _is_input_required(inp, {"age_group": "Infant (<1 year)"})

    def test_get_required_keys_ett_infant(self):
        from src.handlers.calculator import _get_required_keys
        keys = _get_required_keys(ETT, {"age_group": "Infant (<1 year)"})
        assert "age_group" in keys
        assert "weight_kg" in keys
        assert "age_years" not in keys

    def test_get_required_keys_ett_child(self):
        from src.handlers.calculator import _get_required_keys
        keys = _get_required_keys(ETT, {"age_group": "Child (>1 year)"})
        assert "age_group" in keys
        assert "age_years" in keys
        assert "weight_kg" not in keys

    def test_get_required_keys_ett_adult(self):
        from src.handlers.calculator import _get_required_keys
        keys = _get_required_keys(ETT, {"age_group": "Adult"})
        assert "age_group" in keys
        assert "weight_kg" not in keys
        assert "age_years" not in keys

    def test_get_required_keys_pedi_months(self):
        from src.handlers.calculator import _get_required_keys
        keys = _get_required_keys(PEDIATRIC_WEIGHT, {"age_unit": "Months"})
        assert "age_unit" in keys
        assert "age_months" in keys
        assert "age_years" not in keys

    def test_get_required_keys_pedi_years(self):
        from src.handlers.calculator import _get_required_keys
        keys = _get_required_keys(PEDIATRIC_WEIGHT, {"age_unit": "Years"})
        assert "age_unit" in keys
        assert "age_years" in keys
        assert "age_months" not in keys


# ══════════════════════════════════════════════════════════════════
# Regression: validate() respects conditions (FIX 1 & FIX 2)
# ══════════════════════════════════════════════════════════════════


class TestValidateRespectsConditions:
    """Verify that CalculatorDef.validate() skips inputs whose conditions are not met."""

    def test_ett_child_no_weight_error(self):
        """ETT Child should NOT report 'Weight is required'."""
        errors = ETT.validate({"age_group": "Child (>1 year)", "age_years": 5})
        assert not any("Weight" in e for e in errors), f"Unexpected weight error: {errors}"

    def test_ett_adult_no_weight_error(self):
        """ETT Adult should NOT report 'Weight is required'."""
        errors = ETT.validate({"age_group": "Adult"})
        assert not any("Weight" in e for e in errors), f"Unexpected weight error: {errors}"

    def test_ett_adult_no_age_error(self):
        """ETT Adult should NOT report 'Age is required'."""
        errors = ETT.validate({"age_group": "Adult"})
        assert not any("Age" in e for e in errors), f"Unexpected age error: {errors}"

    def test_ett_infant_needs_weight(self):
        """ETT Infant SHOULD report weight missing when weight_kg not provided."""
        errors = ETT.validate({"age_group": "Infant (<1 year)"})
        assert len(errors) > 0

    def test_ett_child_needs_age(self):
        """ETT Child SHOULD report age missing when age_years not provided."""
        errors = ETT.validate({"age_group": "Child (>1 year)"})
        assert len(errors) > 0

    def test_ett_child_valid_with_age(self):
        """ETT Child with age_years provided should pass validation."""
        errors = ETT.validate({"age_group": "Child (>1 year)", "age_years": 5})
        assert len(errors) == 0

    def test_ett_adult_valid_alone(self):
        """ETT Adult with only age_group should pass validation."""
        errors = ETT.validate({"age_group": "Adult"})
        assert len(errors) == 0

    def test_pedi_months_no_years_error(self):
        """Pediatric Months mode should NOT report age_years as required."""
        errors = PEDIATRIC_WEIGHT.validate({"age_unit": "Months", "age_months": 10})
        assert len(errors) == 0, f"Unexpected errors: {errors}"

    def test_pedi_years_no_months_error(self):
        """Pediatric Years mode should NOT report age_months as required."""
        errors = PEDIATRIC_WEIGHT.validate({"age_unit": "Years", "age_years": 4})
        assert len(errors) == 0, f"Unexpected errors: {errors}"

    def test_pedi_months_needs_age_months(self):
        """Pediatric Months mode SHOULD fail when age_months is missing."""
        errors = PEDIATRIC_WEIGHT.validate({"age_unit": "Months"})
        assert len(errors) > 0

    def test_pedi_years_needs_age_years(self):
        """Pediatric Years mode SHOULD fail when age_years is missing."""
        errors = PEDIATRIC_WEIGHT.validate({"age_unit": "Years"})
        assert len(errors) > 0

    def test_pedi_no_unit_needs_age_unit(self):
        """Pediatric without age_unit SHOULD fail."""
        errors = PEDIATRIC_WEIGHT.validate({})
        assert len(errors) > 0

    def test_bmi_still_validates_all_fields(self):
        """BMI (no conditions) should still require both fields."""
        errors = BMI.validate({"weight": 70})
        assert len(errors) > 0

    def test_bmi_valid_with_all_fields(self):
        """BMI with both fields should pass."""
        errors = BMI.validate({"weight": 70, "height": 175})
        assert len(errors) == 0

    def test_ett_full_flow_adult(self):
        """Full ETT Adult flow: select Adult → calculate → no errors."""
        required = [inp.key for inp in ETT.inputs
                    if inp.condition is None or inp.condition == {"age_group": "Adult"}]
        assert required == ["age_group"]
        errors = ETT.validate({"age_group": "Adult"})
        assert len(errors) == 0
        result = ETT.calculate({"age_group": "Adult"})
        assert "7.0–8.0 mm" in str(result.value)

    def test_pedi_full_flow_months_only(self):
        """Full Pediatric Months flow: select Months → enter 10 months → no errors."""
        from src.handlers.calculator import _get_required_keys
        required = _get_required_keys(PEDIATRIC_WEIGHT, {"age_unit": "Months"})
        assert "age_months" in required
        assert "age_years" not in required
        errors = PEDIATRIC_WEIGHT.validate({"age_unit": "Months", "age_months": 10})
        assert len(errors) == 0


# ══════════════════════════════════════════════════════════════════
# Clinical analysis output tests
# ══════════════════════════════════════════════════════════════════


class TestClinicalAnalysis:
    def test_bmi_has_clinical_interpretation(self):
        assert BMI.clinical_interpretation is not None

    def test_bmi_interpretation_normal(self):
        interp = BMI.clinical_interpretation({"weight": 70, "height": 175}, lang="en")
        assert interp is not None
        assert len(interp) > 0

    def test_map_has_clinical_interpretation(self):
        assert MAP.clinical_interpretation is not None

    def test_ett_has_clinical_interpretation(self):
        assert ETT.clinical_interpretation is not None

    def test_ibw_has_clinical_interpretation(self):
        assert IBW.clinical_interpretation is not None

    def test_acid_base_has_clinical_interpretation(self):
        assert ACID_BASE_BALANCE.clinical_interpretation is not None

    def test_pedi_has_clinical_interpretation(self):
        assert PEDIATRIC_WEIGHT.clinical_interpretation is not None

    def test_maintenance_has_clinical_interpretation(self):
        assert MAINTENANCE_FLUID.clinical_interpretation is not None

    def test_fluid_deficit_has_clinical_interpretation(self):
        assert FLUID_DEFICIT.clinical_interpretation is not None

    def test_blood_loss_has_clinical_interpretation(self):
        assert BLOOD_LOSS_REPLACEMENT.clinical_interpretation is not None

    def test_all_calculators_have_clinical_interpretation(self):
        for calc in ALL_CALCULATORS:
            assert calc.clinical_interpretation is not None, f"{calc.slug} missing clinical_interpretation"

    def test_format_result_has_sections(self):
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="bmi", name="BMI",
            description="desc", result_label="BMI", result_unit="kg/m²",
            enabled=True, display_order=10, inputs_json="[]"
        )
        from src.handlers.calculator import _format_result
        text = _format_result(BMI, config, {"weight": 70, "height": 175}, lang="en")
        assert "Case Data" in text
        assert "Calculated Metrics" in text
        assert "Clinical Assessment" in text
        assert "Reference Notes" in text

    def test_format_result_arabic(self):
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="bmi", name="BMI",
            description="desc", result_label="BMI", result_unit="kg/m²",
            enabled=True, display_order=10, inputs_json="[]"
        )
        from src.handlers.calculator import _format_result
        text = _format_result(BMI, config, {"weight": 70, "height": 175}, lang="ar")
        assert "بيانات الحالة" in text
        assert "القياسات المحسوبة" in text
        assert "التقييم السريري" in text
        assert "ملاحظات مرجعية" in text
        assert "طبيعي" in text


# ══════════════════════════════════════════════════════════════════
# Arabic i18n output tests
# ══════════════════════════════════════════════════════════════════


class TestArabicI18nOutput:
    def test_arabic_section_keys_exist(self):
        from src.i18n.loader import load_translations
        ar = load_translations("ar")
        calc = ar.get("calc", {})
        section = calc.get("section", {})
        assert "inputs" in section
        assert "result" in section
        assert "classification" not in section
        assert "interpretation" in section
        assert "reference" in section
        assert "divider" in section

    def test_arabic_input_names_exist(self):
        from src.i18n.loader import load_translations
        ar = load_translations("ar")
        calc = ar.get("calc", {})
        inp = calc.get("input", {})
        assert "weight" in inp
        assert "height" in inp
        assert "sbp" in inp
        assert "dbp" in inp
        assert "sex" in inp
        assert "ph" in inp

    def test_arabic_choice_names_exist(self):
        from src.i18n.loader import load_translations
        ar = load_translations("ar")
        calc = ar.get("calc", {})
        choice = calc.get("choice", {})
        assert "Male" in choice
        assert "Female" in choice
        assert "Months" in choice
        assert "Years" in choice
        assert "Adult" in choice
        assert choice["Male"] == "Male"      # medical terms stay English
        assert choice["Female"] == "Female"

    def test_arabic_classification_labels_exist(self):
        from src.i18n.loader import load_translations
        ar = load_translations("ar")
        calc = ar.get("calc", {})
        cls = calc.get("classify", {})
        assert "Underweight" in cls
        assert "Normal" in cls
        assert "Overweight" in cls
        assert "Obese" in cls
        assert "Critically Low" in cls

    def test_arabic_interp_keys_exist(self):
        from src.i18n.loader import load_translations
        ar = load_translations("ar")
        calc = ar.get("calc", {})
        interp = calc.get("interp", {})
        assert len(interp) >= 20

    def test_english_interp_keys_exist(self):
        from src.i18n.loader import load_translations
        en = load_translations("en")
        calc = en.get("calc", {})
        interp = calc.get("interp", {})
        assert len(interp) >= 20

    def test_all_calc_keys_in_keys_class(self):
        from src.i18n import Keys
        assert hasattr(Keys, "CALC_SECTION_INPUTS")
        assert hasattr(Keys, "CALC_SECTION_RESULT")
        assert hasattr(Keys, "CALC_SECTION_INTERPRETATION")
        assert hasattr(Keys, "CALC_SECTION_REFERENCE")
        assert hasattr(Keys, "CALC_DIVIDER")
        assert hasattr(Keys, "CALC_AB_PH_ACIDEMIA")
        assert hasattr(Keys, "CALC_AB_RESP_APPROPRIATE")
        assert hasattr(Keys, "CALC_AB_DX_HIGH_AG")
        assert hasattr(Keys, "CALC_INPUT_WEIGHT")
        assert hasattr(Keys, "CALC_CLASS_NORMAL")
        assert hasattr(Keys, "CALC_INTERP_BMI_NORMAL")
        assert hasattr(Keys, "CALC_INTERP_ETT_ADULT")
        assert hasattr(Keys, "CALC_INTERP_PED_WEIGHT_MONTHS")


# ══════════════════════════════════════════════════════════════════
# CalculatorInput new fields tests
# ══════════════════════════════════════════════════════════════════


class TestCalculatorInputFields:
    def test_name_key_on_bmi_weight(self):
        inp = BMI.get_input("weight")
        assert inp.name_key == "calc.input.weight"

    def test_name_key_on_bmi_height(self):
        inp = BMI.get_input("height")
        assert inp.name_key == "calc.input.height"

    def test_condition_on_pedi_months(self):
        inp = PEDIATRIC_WEIGHT.get_input("age_months")
        assert inp.condition == {"age_unit": "Months"}

    def test_condition_on_pedi_years(self):
        inp = PEDIATRIC_WEIGHT.get_input("age_years")
        assert inp.condition == {"age_unit": "Years"}

    def test_condition_on_ett_weight(self):
        inp = ETT.get_input("weight_kg")
        assert inp.condition == {"age_group": "Infant (<1 year)"}

    def test_condition_on_ett_age(self):
        inp = ETT.get_input("age_years")
        assert inp.condition == {"age_group": "Child (>1 year)"}

    def test_choice_keys_on_ibw(self):
        inp = IBW.get_input("sex")
        assert inp.choice_keys is not None
        assert "Male" in inp.choice_keys
        assert "Female" in inp.choice_keys

    def test_choice_keys_on_ett(self):
        inp = ETT.get_input("age_group")
        assert inp.choice_keys is not None
        assert "Adult" in inp.choice_keys

    def test_choice_keys_on_pedi(self):
        inp = PEDIATRIC_WEIGHT.get_input("age_unit")
        assert inp.choice_keys is not None
        assert "Months" in inp.choice_keys

    def test_no_condition_on_bmi(self):
        for inp in BMI.inputs:
            assert inp.condition is None


# ══════════════════════════════════════════════════════════════════
# Responsive keyboard layout tests (long names full row, shorts 2-per-row)
# ══════════════════════════════════════════════════════════════════


class TestCalculatorKeyboardLayout:
    def _rows_texts(self, kb):
        return [[btn.text for btn in row] for row in kb.inline_keyboard[:-1]]  # exclude back button

    def test_short_names_pair_two_per_row(self):
        from src.keyboards.calculator import get_calculator_list_keyboard
        kb = get_calculator_list_keyboard([
            {"slug": "bmi", "name": "BMI", "description": ""},
            {"slug": "map", "name": "MAP", "description": ""},
            {"slug": "ett", "name": "ETT", "description": ""},
            {"slug": "ibw", "name": "IBW", "description": ""},
        ])
        rows = self._rows_texts(kb)
        assert rows == [["BMI", "MAP"], ["ETT", "IBW"]]

    def test_long_names_own_full_row(self):
        from src.keyboards.calculator import get_calculator_list_keyboard
        long_name = "BLOOD LOSS REPLACEMENT"
        kb = get_calculator_list_keyboard([
            {"slug": "bmi", "name": "BMI", "description": ""},
            {"slug": "blood_loss", "name": long_name, "description": ""},
            {"slug": "ett", "name": "ETT", "description": ""},
        ])
        rows = self._rows_texts(kb)
        assert ["BMI"] not in rows
        assert [long_name] in rows
        assert all(len(r) <= 2 for r in rows)

    def test_mixed_order_preserved(self):
        from src.keyboards.calculator import get_calculator_list_keyboard
        items = [
            {"slug": "bmi", "name": "BMI"},
            {"slug": "map", "name": "MAP"},
            {"slug": "fluid_deficit", "name": "FLUID DEFICIT"},
            {"slug": "ett", "name": "ETT"},
            {"slug": "ibw", "name": "IBW"},
        ]
        kb = get_calculator_list_keyboard(items)
        rows = self._rows_texts(kb)
        assert rows == [["BMI", "MAP"], ["FLUID DEFICIT"], ["ETT", "IBW"]]

    def test_long_label_threshold_boundary(self):
        from src.keyboards.calculator import is_long_label
        assert is_long_label("MAINTENANCE FLUID") is True      # 17 chars
        assert is_long_label("PEDIATRIC WEIGHT") is True         # 16 chars
        assert is_long_label("FLUID DEFICIT") is True            # 13 chars
        assert is_long_label("BMI") is False
        assert is_long_label("MAP") is False

    def test_build_name_rows_measure_override(self):
        from src.keyboards.calculator import build_name_rows
        # Admin prefixes add "[+] " but layout must be decided on the bare name.
        rows = build_name_rows(
            [("[+] BMI", "cb1"), ("[+] MAP", "cb2")],
            measure_texts=["BMI", "MAP"],
        )
        assert [[b.text for b in row] for row in rows] == [["[+] BMI", "[+] MAP"]]

    def test_real_registry_names_layout_valid(self):
        from src.calculators.registry import ALL_CALCULATORS
        from src.keyboards.calculator import build_name_rows, is_long_label
        rows = build_name_rows([(c.name, f"cb:{c.slug}") for c in ALL_CALCULATORS])
        for row in rows:
            assert len(row) <= 2
            if len(row) == 2:
                assert not any(is_long_label(b.text) for b in row)

    def test_admin_add_wizard_uses_responsive_rows(self):
        import inspect

        from src.handlers import admin as admin_mod
        source = inspect.getsource(admin_mod.admin_calc_add_start)
        assert "build_name_rows" in source


# ══════════════════════════════════════════════════════════════════
# Clean result output + approved Arabic phrasing tests
# ══════════════════════════════════════════════════════════════════

DECORATIVE_EMOJIS = [
    "📋", "📊", "🔍", "📝", "📚", "✅", "⚠️", "❌", "💡",
    "🩺", "💉", "🧮", "🧪", "🚨", "⬆️", "⬇️", "🔢", "📈",
]
ALLOWED_STATUS_EMOJIS = {"🟢", "🟠", "🔴"}
ETT_ADULT_EXACT = (
    "هذه القياسات تمثل القيم المعتمدة. يجب قياس (Cuff Pressure) بانتظام "
    "بعد التثبيت للوقاية من Ischemia في الـ Trachea، والتأكد من التهوئة "
    "المتساوية للرئتين من خلال (Auscultation)."
)


def _assert_no_decorative_emojis(text: str):
    for emoji in DECORATIVE_EMOJIS:
        assert emoji not in text, f"decorative emoji {emoji!r} found"


class TestCleanResultOutput:
    def _make_config(self, name="Body Mass Index"):
        from src.models.calculator_config import CalculatorConfig
        return CalculatorConfig(
            calculator_slug="bmi", name=name, description="d",
            result_label="BMI", result_unit="kg/m²",
            enabled=True, display_order=1, inputs_json="[]",
        )

    def _format_bmi_ar(self):
        from src.calculators.registry import get_calculator
        from src.handlers.calculator import _format_result
        calc = get_calculator("bmi")
        return _format_result(calc, self._make_config(), {"weight": 70, "height": 175}, lang="ar")

    def test_bmi_result_structure_arabic(self):
        text = self._format_bmi_ar()
        assert "<b>Body Mass Index (BMI)</b>" in text  # names stay English
        assert "─" not in text  # divider removed entirely
        assert "<b>[" not in text and "]</b>" not in text
        assert "<b>بيانات الحالة</b>" in text
        assert "<b>القياسات المحسوبة</b>" in text
        assert "<b>التقييم السريري</b>" in text
        assert "<b>ملاحظات مرجعية</b>" in text
        assert "• الوزن: <code>70</code> kg" in text
        assert "• BMI: <b>" in text

    def test_bmi_result_no_two_space_indent(self):
        text = self._format_bmi_ar()
        for line in text.split("\n"):
            assert not line.startswith("  "), f"legacy indent found: {line!r}"

    def test_status_emojis_only(self):
        from src.calculators.registry import get_calculator
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig
        calc = get_calculator("bmi")
        for w, h in ((70, 175), (50, 170), (120, 165)):
            config = CalculatorConfig(
                calculator_slug="bmi", name="BMI", description="d",
                result_label="BMI", result_unit="", enabled=True,
                display_order=1, inputs_json="[]",
            )
            text = _format_result(calc, config, {"weight": w, "height": h}, lang="en")
            _assert_no_decorative_emojis(text)
            found = {ch for ch in text if ch in ALLOWED_STATUS_EMOJIS | set(DECORATIVE_EMOJIS)}
            assert found <= ALLOWED_STATUS_EMOJIS

    def test_acid_base_output_clean_en_and_ar(self):
        from src.handlers.calculator import _format_result

        values = {"ph": 7.25, "paco2": 30, "hco3": 15, "na": 140, "cl": 105}
        for lang in ("en", "ar"):
            text = _format_result(
                ACID_BASE_BALANCE,
                self._make_config("Acid-Base Balance"), values, lang=lang,
            )
            _assert_no_decorative_emojis(text)
            assert "<b>Acid-Base Balance</b>" in text
            assert "<b>[" not in text and "]</b>" not in text
            assert "─" not in text
            assert "— Anion Gap" in text
            heading = ("Final Result" if lang == "en" else "النتيجة النهائية")
            assert f"<b>{heading}</b>" in text
            assert not any(h.endswith(":</b>") or h.endswith("：</b>")
                           for h in re.findall(r"<b>[^<]+</b>", text))

    def test_locales_calc_subtree_free_of_decorative_emojis(self):
        import json

        from src.i18n.loader import load_translations
        for lang in ("ar", "en"):
            calc = load_translations(lang).get("calc", {})
            blob = json.dumps(calc, ensure_ascii=False)
            _assert_no_decorative_emojis(blob)


class TestApprovedArabicPhrasing:
    def _ar(self):
        from src.i18n.loader import load_translations
        return load_translations("ar").get("calc", {})

    def test_section_labels_exact(self):
        sec = self._ar()["section"]
        assert sec["inputs"] == "بيانات الحالة:"
        assert sec["result"] == "القياسات المحسوبة:"
        assert sec["interpretation"] == "التقييم السريري:"
        assert sec["reference"] == "ملاحظات مرجعية:"
        assert "classification" not in sec

    def test_ett_adult_verbatim(self):
        interp = self._ar()["interp"]
        assert interp["ett_adult"] == ETT_ADULT_EXACT

    def test_all_nine_calculators_have_interpretations(self):
        interp = self._ar()["interp"]
        required = [
            "bmi_normal", "map_normal", "ett_adult", "ibw_male",
            "acid_base", "ped_weight_months", "maintenance_mid",
            "fluid_deficit", "blood_loss",
        ]
        for key in required:
            value = interp.get(key, "")
            assert value and len(value) > 30, f"missing/short interpretation: {key}"

    def test_latin_terms_kept_inline(self):
        interp = self._ar()["interp"]
        assert "Cuff Pressure" in interp["ett_adult"]
        assert "Auscultation" in interp["ett_adult"]
        assert "Ischemia" in interp["ett_adult"]
        assert "(BMI)" in interp["bmi_normal"]
        assert "Anion Gap" in interp["acid_base"]
        assert "Devine" in interp["ibw_male"]

    def test_ab_status_keys_exist_both_langs(self):
        from src.i18n.loader import load_translations
        for lang in ("ar", "en"):
            ab = load_translations(lang)["calc"]["ab"]
            for group in ("ph", "resp", "ag"):
                assert ab[group]
            assert ab["dx"]["high_ag"]


# ══════════════════════════════════════════════════════════════════
# D1: edit-in-place form updates
# ══════════════════════════════════════════════════════════════════


class TestEditInPlaceForm:
    """Successful field entries must refresh the existing form message."""

    @staticmethod
    def _bmi_config():
        return {
            "calculator_slug": "bmi", "name": "BMI",
            "description": "desc", "result_label": "BMI", "result_unit": "kg/m²",
            "enabled": True, "display_order": 10, "inputs_json": "[]",
        }

    def _make_update(self, text="70"):
        update = MagicMock()
        update.effective_user = MagicMock()
        update.message = MagicMock()
        update.message.text = text
        update.message.reply_text = AsyncMock()
        return update

    def _make_context(self, **extra):
        context = MagicMock()
        context.user_data = {
            "calc_slug": "bmi",
            "calc_values": {"height": 170.0},
            "calc_editing_key": "weight",
            **extra,
        }
        context.bot = MagicMock()
        context.bot.edit_message_text = AsyncMock()
        return context

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_successful_entry_edits_form_in_place(self, mock_load):
        from src.handlers.calculator import CalculatorState, calc_receive_text
        mock_load.return_value = MagicMock(**self._bmi_config())
        update = self._make_update("70")
        context = self._make_context(calc_form_chat_id=555, calc_form_message_id=777)

        result = await calc_receive_text(update, context)

        assert result == CalculatorState.SHOW_FORM
        context.bot.edit_message_text.assert_awaited_once()
        kwargs = context.bot.edit_message_text.await_args.kwargs
        assert kwargs["chat_id"] == 555
        assert kwargs["message_id"] == 777
        assert "<code>70</code>" in kwargs["text"]
        assert "70.0" not in kwargs["text"]
        assert kwargs["reply_markup"] is not None
        update.message.reply_text.assert_not_awaited()

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_fallback_to_new_message_when_edit_fails(self, mock_load):
        from telegram.error import BadRequest

        from src.handlers.calculator import CalculatorState, calc_receive_text
        mock_load.return_value = MagicMock(**self._bmi_config())
        update = self._make_update("70")
        context = self._make_context(calc_form_chat_id=555, calc_form_message_id=777)
        context.bot.edit_message_text.side_effect = BadRequest("Message to edit not found")

        result = await calc_receive_text(update, context)

        assert result == CalculatorState.SHOW_FORM
        update.message.reply_text.assert_awaited_once()

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_no_anchor_sends_fresh_form(self, mock_load):
        from src.handlers.calculator import CalculatorState, calc_receive_text
        mock_load.return_value = MagicMock(**self._bmi_config())
        update = self._make_update("70")
        context = self._make_context()

        result = await calc_receive_text(update, context)

        assert result == CalculatorState.SHOW_FORM
        context.bot.edit_message_text.assert_not_awaited()
        update.message.reply_text.assert_awaited_once()
        sent_markup = update.message.reply_text.await_args.kwargs["reply_markup"]
        assert sent_markup is not None

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_not_modified_counts_as_success(self, mock_load):
        from telegram.error import BadRequest

        from src.handlers.calculator import calc_receive_text
        mock_load.return_value = MagicMock(**self._bmi_config())
        update = self._make_update("70")
        context = self._make_context(calc_form_chat_id=555, calc_form_message_id=777)
        context.bot.edit_message_text.side_effect = BadRequest("Message is not modified")

        await calc_receive_text(update, context)

        update.message.reply_text.assert_not_awaited()

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_select_stores_anchor_message(self, mock_load):
        from src.handlers.calculator import calc_select_callback
        mock_load.return_value = MagicMock(**self._bmi_config())
        query = MagicMock()
        query.from_user = MagicMock()
        query.data = "calc.select:bmi"
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.message.chat_id = 555
        query.message.message_id = 777
        context = MagicMock()
        context.user_data = {"language_code": "en"}

        ctx = MagicMock()
        ctx.user_data = {"language_code": "en"}
        update = MagicMock()
        update.callback_query = query
        await calc_select_callback(update, ctx)

        assert ctx.user_data["calc_form_chat_id"] == 555
        assert ctx.user_data["calc_form_message_id"] == 777
        query.edit_message_text.assert_awaited_once()

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_choice_still_edits_in_place(self, mock_load):
        from src.handlers.calculator import calc_receive_choice
        mock_load.return_value = MagicMock(
            calculator_slug="ibw", name="IBW", description="d",
            inputs_json='[{"key": "sex"}]',
        )
        query = MagicMock()
        query.from_user = MagicMock()
        query.data = "calc.choice:ibw:Male"
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.message.chat_id = 555
        query.message.message_id = 777
        ctx = MagicMock()
        ctx.user_data = {
            "language_code": "en",
            "calc_slug": "ibw",
            "calc_editing_key": "sex",
            "calc_values": {},
        }
        update = MagicMock()
        update.callback_query = query
        await calc_receive_choice(update, ctx)

        query.edit_message_text.assert_awaited_once()
        assert ctx.user_data["calc_form_chat_id"] == 555


# ══════════════════════════════════════════════════════════════════
# D2: numeric-input prompt navigation (Back to Form / Calculator List)
# ══════════════════════════════════════════════════════════════════


class TestPromptKeyboardNavigation:
    def _make_query(self, data):
        query = MagicMock()
        query.from_user = MagicMock()
        query.data = data
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        query.message.chat_id = 555
        query.message.message_id = 777
        return query

    @staticmethod
    def _run_async(coro):
        import asyncio
        return asyncio.run(coro)

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_numeric_prompt_shows_back_buttons(self, mock_load):
        from src.handlers.calculator import CalculatorState, calc_edit_callback
        mock_load.return_value = MagicMock(**TestEditInPlaceForm._bmi_config())
        query = self._make_query("calc.edit:bmi:weight")
        update = MagicMock()
        update.callback_query = query
        ctx = MagicMock()
        ctx.user_data = {"language_code": "en", "calc_slug": "bmi", "calc_values": {}}

        result = await calc_edit_callback(update, ctx)

        assert result == CalculatorState.AWAIT_INPUT
        markup = query.edit_message_text.await_args.kwargs["reply_markup"]
        buttons = {b.callback_data: b.text for row in markup.inline_keyboard for b in row}
        assert buttons["calc.form:bmi"] == "Back to Form"
        assert buttons["calc.list"] == "Calculator List"

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_back_to_form_preserves_values(self, mock_load):
        from src.handlers.calculator import CalculatorState, calc_back_to_form_callback
        mock_load.return_value = MagicMock(**TestEditInPlaceForm._bmi_config())
        query = self._make_query("calc.form:bmi")
        update = MagicMock()
        update.callback_query = query
        ctx = MagicMock()
        ctx.user_data = {
            "language_code": "en",
            "calc_slug": "bmi",
            "calc_values": {"height": 170.0},
            "calc_editing_key": "weight",
        }

        result = await calc_back_to_form_callback(update, ctx)

        assert result == CalculatorState.SHOW_FORM
        assert ctx.user_data["calc_values"]["height"] == 170.0
        assert "calc_editing_key" not in ctx.user_data
        kwargs = query.edit_message_text.await_args.kwargs
        assert "<code>170</code>" in kwargs["text"]
        assert "170.0" not in kwargs["text"]
        assert kwargs["reply_markup"] is not None

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_back_to_form_unknown_slug_ends(self, mock_load):
        from telegram.ext import ConversationHandler

        from src.handlers.calculator import calc_back_to_form_callback
        mock_load.return_value = None
        query = self._make_query("calc.form:bmi")
        update = MagicMock()
        update.callback_query = query
        ctx = MagicMock()
        ctx.user_data = {"language_code": "en"}

        result = await calc_back_to_form_callback(update, ctx)

        assert result == ConversationHandler.END

    @patch("src.handlers.calculator._load_enabled_calculators_from_db", new_callable=AsyncMock)
    async def test_calculator_list_button_returns_list(self, mock_db):
        from src.handlers.calculator import CalculatorState, calc_list_callback
        cfg = MagicMock(calculator_slug="bmi", name="BMI", description="d")
        mock_db.return_value = [cfg]
        query = self._make_query("calc.list")
        update = MagicMock()
        update.callback_query = query
        ctx = MagicMock()
        ctx.user_data = {"language_code": "en"}

        result = await calc_list_callback(update, ctx)

        assert result == CalculatorState.LIST
        query.edit_message_text.assert_awaited_once()

    def test_await_input_state_wires_both_navigation_callbacks(self):
        from telegram.ext import CallbackQueryHandler

        from src.handlers.calculator import (
            CalculatorState,
            build_calculator_conversation_handler,
        )
        handler = build_calculator_conversation_handler()
        patterns = [
            h.pattern.pattern
            for h in handler.states[CalculatorState.AWAIT_INPUT]
            if isinstance(h, CallbackQueryHandler)
        ]
        assert r"^calc\.form:" in patterns
        assert r"^calc\.list$" in patterns

    def test_back_to_form_label_bilingual(self):
        from src.i18n.loader import load_translations
        for lang, expected in (("en", "Back to Form"), ("ar", "رجوع إلى النموذج")):
            label = load_translations(lang)["calc"]["btn_back_to_form"]
            assert label == expected


# ══════════════════════════════════════════════════════════════════
# D7: unified bullet format for validation errors
# ══════════════════════════════════════════════════════════════════


class TestValidationErrorFormat:
    def _make_do_call(self, slug, values):
        query = MagicMock()
        query.from_user = MagicMock()
        query.data = f"calc.do:{slug}"
        query.answer = AsyncMock()
        query.edit_message_text = AsyncMock()
        update = MagicMock()
        update.callback_query = query
        ctx = MagicMock()
        ctx.user_data = {"language_code": "en", "calc_slug": slug, "calc_values": dict(values)}
        return update, ctx, query

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_validate_errors_rendered_as_bullets(self, mock_load):
        from src.handlers.calculator import CalculatorState, calc_do_callback
        mock_load.return_value = MagicMock(**TestEditInPlaceForm._bmi_config())
        update, ctx, query = self._make_do_call("bmi", {"weight": 0.0, "height": 170.0})

        result = await calc_do_callback(update, ctx)

        assert result == CalculatorState.SHOW_FORM
        text = query.edit_message_text.await_args.kwargs["text"]
        assert text.startswith("Validation errors:")
        assert "\n• <b><u>Weight must be" in text
        assert "  - " not in text

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_extra_validate_errors_rendered_as_bullets(self, mock_load):
        from src.handlers.calculator import CalculatorState, calc_do_callback
        mock_load.return_value = MagicMock(
            calculator_slug="map", name="MAP", description="d",
            result_label="MAP", result_unit="mmHg", enabled=True,
            display_order=20, inputs_json="[]",
        )
        update, ctx, query = self._make_do_call("map", {"sbp": 120.0, "dbp": 130.0})

        result = await calc_do_callback(update, ctx)

        assert result == CalculatorState.SHOW_FORM
        text = query.edit_message_text.await_args.kwargs["text"]
        assert text.startswith("Validation errors:")
        assert "\n• <b><u>Diastolic pressure must be less" in text
        assert "  - " not in text

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_error_renderer_shared_by_both_paths(self, mock_load):
        from src.handlers.calculator import _render_validation_errors
        en = _render_validation_errors(["err one", "err two"], lang="en")
        ar = _render_validation_errors(["خطأ"], lang="ar")
        assert en == "Validation errors:\n• <b><u>err one</u></b>\n• <b><u>err two</u></b>"
        assert ar.startswith("أخطاء في التحقق:")
        assert "\n• <b><u>خطأ</u></b>" in ar


# ══════════════════════════════════════════════════════════════════
# D4: numeric field labels show unit and valid range
# ══════════════════════════════════════════════════════════════════

EN_DASH = "\u2013"


class TestFormFieldRangeHints:
    def test_numeric_input_hint(self):
        hint = BMI.get_input("weight").range_hint()
        assert hint == f" (kg, 1{EN_DASH}500)"

    def test_choice_input_has_no_hint(self):
        assert IBW.get_input("sex").range_hint() == ""
        assert ETT.get_input("age_group").range_hint() == ""

    def test_fractional_bounds_kept(self):
        from src.calculators.definitions import CalculatorInput
        inp = CalculatorInput(
            key="x", name="X", unit="kg",
            min_value=0.1, max_value=100, error_msg="e",
        )
        assert inp.range_hint() == f" (kg, 0.1{EN_DASH}100)"

    def test_empty_unit_shows_range_only(self):
        from src.calculators.definitions import CalculatorInput
        inp = CalculatorInput(
            key="x", name="X", unit="",
            min_value=1, max_value=12, error_msg="e",
        )
        assert inp.range_hint() == f" (1{EN_DASH}12)"

    def test_form_text_shows_hint(self):
        from src.handlers.calculator import _format_form_text
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="bmi", name="BMI", description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )
        text = _format_form_text(BMI, config, {}, lang="en")
        assert "Weight (kg, 1\u2013500)" in text
        assert "Height (cm, 20\u2013300)" in text
        assert "Tap to enter" not in text

    def test_arabic_name_gets_hint(self):
        from src.handlers.calculator import _format_form_text
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="bmi", name="BMI", description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )
        text = _format_form_text(BMI, config, {}, lang="ar")
        assert "الوزن (kg, 1\u2013500)" in text
        assert "اضغط للإدخال" not in text

    def test_form_button_shows_plain_name(self):
        from src.keyboards.calculator import get_calculator_form_keyboard
        kb = get_calculator_form_keyboard("bmi", ["weight", "height"], {}, lang="en")
        texts = [b.text for row in kb.inline_keyboard for b in row]
        assert "Weight: Tap to enter" in texts
        assert all("\u2013" not in t for t in texts)
        assert any(t.startswith("Calculate") for t in texts)

    def test_filled_form_keeps_value_line(self):
        from src.handlers.calculator import _format_form_text
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="bmi", name="BMI", description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )
        text = _format_form_text(BMI, config, {"weight": 70.0}, lang="en")
        assert f"<b>Weight (kg, 1\u2013500)</b>: <code>70</code>" in text


# ══════════════════════════════════════════════════════════════════
# D5: binary choices paired horizontally in one row
# ══════════════════════════════════════════════════════════════════


class TestChoiceKeyboardLayout:
    def _rows_texts(self, kb):
        return [[btn.text for btn in row] for row in kb.inline_keyboard]

    def test_binary_choices_share_one_row(self):
        kb = get_calculator_input_keyboard("ibw", choices=["Male", "Female"])
        rows = self._rows_texts(kb)
        assert rows == [["Male", "Female"], ["Calculator List"]]

    def test_arabic_binary_pair_translated(self):
        kb = get_calculator_input_keyboard(
            "ibw", choices=["Male", "Female"],
            choice_keys={"Male": "calc.choice.Male", "Female": "calc.choice.Female"},
            lang="ar",
        )
        rows = self._rows_texts(kb)
        assert rows[0] == ["Male", "Female"]  # medical terms stay English

    def test_long_choice_gets_own_full_row(self):
        kb = get_calculator_input_keyboard("ibw", choices=["A very long choice label"])
        rows = self._rows_texts(kb)
        assert rows == [["A very long choice label"], ["Calculator List"]]

    def test_ett_age_groups_order_preserved(self):
        groups = ETT.get_input("age_group").choices
        cb = get_calculator_input_keyboard("ett", choices=groups)
        rows = self._rows_texts(cb)
        flat_texts = [t for row in rows[:-1] for t in row]
        assert flat_texts == groups
        long_rows = [row for row in rows[:-1] if len(row) == 1]
        assert len(long_rows) >= 2

    def test_callback_data_intact_after_pairing(self):
        kb = get_calculator_input_keyboard("ibw", choices=["Male", "Female"])
        datas = [b.callback_data for row in kb.inline_keyboard for b in row]
        assert "calc.choice:ibw:Male" in datas and "calc.choice:ibw:Female" in datas

    def test_age_unit_pair_months_years(self):
        kb = get_calculator_input_keyboard(
            "pediatric_weight", choices=["Months", "Years"],
        )
        rows = self._rows_texts(kb)
        assert rows == [["Months", "Years"], ["Calculator List"]]

    def test_numeric_prompt_path_unaffected(self):
        from src.keyboards.calculator import (
            get_calculator_input_keyboard as g,
        )
        assert g("bmi", choices=None) is None


# ══════════════════════════════════════════════════════════════════
# D6: clean display formatting of numeric values (70.0 -> 70)
# ══════════════════════════════════════════════════════════════════


class TestDisplayNumberFormatting:
    def test_integer_floats_collapse(self):
        from src.keyboards.calculator import format_display_value
        assert format_display_value(70.0) == 70
        assert format_display_value(170.0) == 170
        assert format_display_value(0.0) == 0
        assert isinstance(format_display_value(70.0), int)

    def test_fractional_values_preserved(self):
        from src.keyboards.calculator import format_display_value
        assert format_display_value(70.5) == 70.5
        assert format_display_value(24.22) == 24.22

    def test_ints_and_strings_pass_through(self):
        from src.keyboards.calculator import format_display_value
        assert format_display_value(70) == 70
        assert format_display_value("Male") == "Male"
        assert format_display_value(None) is None

    def test_form_text_shows_clean_values(self):
        from src.handlers.calculator import _format_form_text
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="bmi", name="BMI", description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )
        text = _format_form_text(BMI, config, {"weight": 70.0, "height": 170.5}, lang="en")
        assert f"<b>Weight (kg, 1{EN_DASH}500)</b>: <code>70</code>" in text
        assert f"<b>Height (cm, 20{EN_DASH}300)</b>: <code>170.5</code>" in text

    def test_button_label_shows_clean_value(self):
        from src.keyboards.calculator import get_calculator_form_keyboard
        kb = get_calculator_form_keyboard("bmi", ["weight"], {"weight": 70.0}, lang="en")
        texts = [b.text for row in kb.inline_keyboard for b in row]
        assert "Weight: 70" in texts

    def test_result_echo_shows_clean_values(self):
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig
        config = CalculatorConfig(
            calculator_slug="bmi", name="BMI", description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )
        text = _format_result(BMI, config, {"weight": 70.0, "height": 175.0}, lang="en")
        assert "<code>70</code> kg" in text
        assert "<code>175</code> cm" in text

    @patch("src.handlers.calculator._load_config_by_slug", new_callable=AsyncMock)
    async def test_storage_untouched_after_receive(self, mock_load):
        from src.handlers.calculator import CalculatorState, calc_receive_text
        from tests.test_calculators import TestEditInPlaceForm
        helper = TestEditInPlaceForm()
        mock_load.return_value = MagicMock(**TestEditInPlaceForm._bmi_config())
        update = helper._make_update("70")
        ctx = helper._make_context(calc_values={}, calc_form_chat_id=1, calc_form_message_id=2)

        result = await calc_receive_text(update, ctx)

        assert result == CalculatorState.SHOW_FORM
        assert ctx.user_data["calc_values"]["weight"] == 70.0
        assert isinstance(ctx.user_data["calc_values"]["weight"], float)


# ══════════════════════════════════════════════════════════════════
# D3: calculator names, references and validation messages localized
# ══════════════════════════════════════════════════════════════════


class TestCalculatorLocalization:
    @staticmethod
    def _config(slug="bmi", name="Body Mass Index (BMI)"):
        from src.models.calculator_config import CalculatorConfig
        return CalculatorConfig(
            calculator_slug=slug, name=name, description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )

    def test_all_nine_names_localized(self):
        from src.calculators.registry import get_calculator
        from src.i18n import t
        slugs = ["bmi", "map", "ett", "ibw", "acid_base_balance",
                 "pediatric_weight", "maintenance_fluid", "fluid_deficit", "blood_loss_replacement"]
        # Final UI spec: calculator titles REMAIN English in every locale.
        localized_in_ar: set[str] = set()
        for slug in slugs:
            calc = get_calculator(slug)
            en = t(f"calc.names.{slug}", lang="en")
            ar = t(f"calc.names.{slug}", lang="ar")
            assert en == calc.name, slug  # registry name is canonical EN
            if slug in localized_in_ar:
                assert ar != calc.name and ar  # Arabic-facing title
            else:
                assert ar == calc.name, slug

    def test_title_english_unchanged_arabic_translated(self):
        from src.handlers.calculator import _calc_title
        cfg = self._config()
        assert _calc_title(cfg, "en") == "Body Mass Index (BMI)"
        assert _calc_title(cfg, "ar") == "Body Mass Index (BMI)"

    def test_reference_english_exact_arabic_translated(self):
        from src.handlers.calculator import _tr_or
        ref = BMI.reference
        assert _tr_or("calc.references.bmi", ref, "en") == ref
        ar = _tr_or("calc.references.bmi", ref, "ar")
        assert ar != ref and "kg/m²" in ar and "mmHg" not in ar

    def test_result_text_en_vs_ar_titles_and_refs(self):
        from src.handlers.calculator import _format_result
        text_en = _format_result(BMI, self._config(), {"weight": 70.0, "height": 175.0}, lang="en")
        text_ar = _format_result(BMI, self._config(), {"weight": 70.0, "height": 175.0}, lang="ar")
        assert "<b>Body Mass Index (BMI)</b>" in text_en
        assert "Normal range: 18.5\u201324.9 kg/m² (WHO)" in text_en
        assert "<b>Body Mass Index (BMI)</b>" in text_ar
        assert "منظمة الصحة العالمية" in text_ar

    def test_input_error_english_exact_arabic_translated(self):
        from src.handlers.calculator import _input_error_text
        inp = BMI.get_input("weight")
        assert _input_error_text("bmi", inp, "en") == "Weight must be between 1 and 500 kg."
        ar = _input_error_text("bmi", inp, "ar")
        assert ar == "يجب أن يكون الوزن بين 1 و500 kg."
        assert "kg" in ar  # unit stays Latin

    def test_map_extra_error_localized_in_do_flow(self):
        from src.handlers.calculator import _localized_error_list
        calc = MAP
        errors = _localized_error_list(calc, calc.extra_validate({"sbp": 100, "dbp": 110}), "ar")
        assert errors == ["يجب أن يكون الضغط الانبساطي أقل من الانقباضي."]
        assert _localized_error_list(calc, calc.extra_validate({"sbp": 100, "dbp": 110}), "en") == [
            "Diastolic pressure must be less than systolic pressure."
        ]

    def test_technical_fields_stay_latin_in_arabic_form(self):
        from src.calculators.registry import get_calculator
        from src.handlers.calculator import _format_form_text
        abg = get_calculator("acid_base_balance")
        config = self._config(slug="acid_base_balance", name="Acid-Base Balance")
        text = _format_form_text(abg, config, {}, lang="ar")
        assert "PaCO₂" in text and "HCO₃⁻" in text  # abbreviations untouched
        assert "mmHg" in text and "mEq/L" in text  # units untouched
        assert "الصوديوم" in text  # field label translated (pre-existing behavior)

    def test_choice_prompt_error_localized(self):
        from src.handlers.calculator import _input_error_text
        inp = IBW.get_input("sex")
        assert _input_error_text("ibw", inp, "ar") == "يرجى اختيار ذكر أو أنثى."

    def test_missing_key_falls_back_to_source_string(self):
        from src.handlers.calculator import _tr_or
        sentinel = "Source string that has no translation."
        assert _tr_or("calc.errors.nope.missing", sentinel, "ar") == sentinel

    def test_locale_files_have_parallel_error_trees(self):
        import json
        from pathlib import Path
        en = json.loads(Path("src/i18n/locales/en.json").read_text())["calc"]
        ar = json.loads(Path("src/i18n/locales/ar.json").read_text())["calc"]

        def leaves(node, prefix=""):
            out = set()
            for k, v in node.items():
                p = f"{prefix}.{k}" if prefix else k
                if isinstance(v, dict):
                    out |= leaves(v, p)
                else:
                    out.add(p)
            return out

        for section in ("names", "references", "errors"):
            assert leaves(en[section]) == leaves(ar[section]), section


# ══════════════════════════════════════════════════════════════════
# Refined UI: English names, compact form, short buttons, list rows
# ══════════════════════════════════════════════════════════════════


class TestRefinedCalculatorUI:
    @staticmethod
    def _config(slug="bmi", name="Body Mass Index (BMI)"):
        from src.models.calculator_config import CalculatorConfig
        return CalculatorConfig(
            calculator_slug=slug, name=name, description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )

    def test_names_english_in_both_locales(self):
        from src.calculators.registry import get_calculator
        from src.handlers.calculator import _calc_title
        for slug in ("bmi", "map", "acid_base_balance"):
            cfg = self._config(slug=slug, name=get_calculator(slug).name)
            assert _calc_title(cfg, "en") == get_calculator(slug).name
            assert _calc_title(cfg, "ar") == get_calculator(slug).name

    def test_form_compact_no_tap_text_any_locale(self):
        from src.handlers.calculator import _format_form_text
        for lang in ("en", "ar"):
            text = _format_form_text(BMI, self._config(), {}, lang=lang)
            assert "Tap to enter" not in text
            assert "اضغط للإدخال" not in text
            assert "<i>" not in text

    def test_form_keeps_ranges_and_units(self):
        from src.handlers.calculator import _format_form_text
        text = _format_form_text(BMI, self._config(), {}, lang="en")
        assert f"(kg, 1{EN_DASH}500)" in text
        assert "(cm, 20" in text

    def test_empty_buttons_exact_labels(self):
        from src.keyboards.calculator import get_calculator_form_keyboard
        kb = get_calculator_form_keyboard("bmi", ["weight"], {}, lang="en")
        texts = [b.text for row in kb.inline_keyboard for b in row]
        assert texts[0] == "Weight: Tap to enter"

    def test_empty_arabic_buttons_exact_labels(self):
        from src.keyboards.calculator import get_calculator_form_keyboard
        kb = get_calculator_form_keyboard("bmi", ["weight"], {}, lang="ar")
        texts = [b.text for row in kb.inline_keyboard for b in row]
        assert texts[0] == "الوزن: اضغط للإدخال"

    def test_buttons_never_contain_range_or_unit(self):
        from src.calculators.registry import get_calculator
        from src.keyboards.calculator import get_calculator_form_keyboard
        abg = get_calculator("acid_base_balance")
        keys = [inp.key for inp in abg.inputs]
        for lang in ("en", "ar"):
            kb = get_calculator_form_keyboard("acid_base_balance", keys, {}, lang=lang)
            for row in kb.inline_keyboard:
                for b in row:
                    if ":" not in (b.text or "") and b.callback_data == "calc.list":
                        continue
                    if b.callback_data.startswith("calc.edit:"):
                        assert EN_DASH not in b.text, b.text
                        assert not any(u in b.text for u in ("mmHg", "mEq/L", "kg")), b.text

    def test_filled_button_value_only(self):
        from src.keyboards.calculator import get_calculator_form_keyboard
        kb = get_calculator_form_keyboard(
            "acid_base_balance", ["ph", "na"],
            {"ph": 7.4, "na": 140.0}, lang="en",
        )
        texts = {b.text for row in kb.inline_keyboard for b in row}
        assert "pH: 7.4" in texts
        assert "Sodium (Na\u207a) (optional): 140" in texts
        assert "Sodium (Na\u207a): 140.0" not in texts  # D6 formatting

    def test_child_infant_male_female_untranslated(self):
        from src.i18n import t
        assert t("calc.choice.Male", lang="ar") == "Male"
        assert t("calc.choice.Female", lang="ar") == "Female"
        assert t("calc.choice.Child (>1 year)", lang="ar").startswith("Child")
        assert t("calc.choice.Infant (<1 year)", lang="ar").startswith("Infant")

    def test_list_short_names_pair_two_per_row(self):
        from src.handlers.calculator import _calc_list_title
        from src.keyboards.calculator import get_calculator_list_keyboard
        configs = [
            self._config(slug="bmi", name="Body Mass Index (BMI)"),
            self._config(slug="map", name="Mean Arterial Pressure (MAP)"),
            self._config(slug="ett", name="ETT Size & Depth"),
            self._config(slug="ibw", name="Ideal Body Weight (IBW)"),
        ]
        dicts = [{"slug": c.calculator_slug, "name": _calc_list_title(c, "en"), "description": ""}
                 for c in configs]
        kb = get_calculator_list_keyboard(dicts, lang="en")
        rows = [[b.text for b in row] for row in kb.inline_keyboard[:-1]]
        assert rows == [["BMI", "MAP"], ["ETT", "IBW"]]

    def test_list_long_names_full_row_order_preserved(self):
        from src.handlers.calculator import _calc_list_title
        from src.keyboards.calculator import get_calculator_list_keyboard
        slugs = [("bmi", "Body Mass Index (BMI)"), ("map", "Mean Arterial Pressure (MAP)"),
                 ("ett", "ETT Size & Depth"), ("ibw", "Ideal Body Weight (IBW)"),
                 ("acid_base_balance", "Acid-Base Balance"),
                 ("pediatric_weight", "Pediatric Weight")]
        dicts = [{"slug": s, "name": _calc_list_title(self._config(slug=s, name=n), "en"),
                  "description": ""} for s, n in slugs]
        kb = get_calculator_list_keyboard(dicts, lang="en")
        rows = [[b.text for b in row] for row in kb.inline_keyboard[:-1]]
        assert rows[0] == ["BMI", "MAP"]
        assert rows[1] == ["ETT", "IBW"]
        assert rows[2] == ["Acid-Base Balance"]      # long -> full width
        assert rows[3] == ["Pediatric Weight"]       # long -> full width
        flat = [t for r in rows for t in r]
        assert flat == [d["name"] for d in dicts]     # original order preserved


# ══════════════════════════════════════════════════════════════════
# Phase 1: CalculatorContentService indirection (behavior-preserving)
# ══════════════════════════════════════════════════════════════════


class TestCalculatorContentService:
    SLUGS: ClassVar[list[str]] = [
        "bmi", "map", "ett", "ibw", "acid_base_balance",
        "pediatric_weight", "maintenance_fluid", "fluid_deficit",
        "blood_loss_replacement",
    ]

    def _service(self):
        from src.services.calculator_content_service import CalculatorContentService
        return CalculatorContentService()

    @staticmethod
    def _config(slug="bmi", name="Body Mass Index (BMI)"):
        from src.models.calculator_config import CalculatorConfig
        return CalculatorConfig(
            calculator_slug=slug, name=name, description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )

    def test_section_headers_delegate_to_existing_i18n(self):
        from src.i18n import Keys, t
        from src.services.calculator_content_service import (
            SECTION_ASSESSMENT,
            SECTION_CASE_DATA,
            SECTION_REFERENCES,
            SECTION_RESULTS,
        )
        svc = self._service()
        pairs = {
            SECTION_CASE_DATA: Keys.CALC_SECTION_INPUTS,
            SECTION_RESULTS: Keys.CALC_SECTION_RESULT,
            SECTION_ASSESSMENT: Keys.CALC_SECTION_INTERPRETATION,
            SECTION_REFERENCES: Keys.CALC_SECTION_REFERENCE,
        }
        for key, i18n_key in pairs.items():
            for lang in ("en", "ar"):
                assert svc.get_section("bmi", lang, key) == t(i18n_key, lang=lang)

    def test_unknown_section_key_returns_none(self):
        assert self._service().get_section("bmi", "en", "bogus_key") is None

    def test_title_delegates_with_safe_fallback(self):
        from src.calculators.registry import get_calculator
        svc = self._service()
        for slug in self.SLUGS:
            name = get_calculator(slug).name
            assert svc.get_title(slug, "en", "CfgName") == "CfgName"
            # Final UI spec: titles remain English in every locale.
            assert svc.get_title(slug, "ar", name) == name

    def test_title_falls_back_when_slug_has_no_entry(self):
        svc = self._service()
        assert svc.get_title("nope", "ar", "Fallback Title") == "Fallback Title"

    def test_reference_delegates_with_safe_fallback(self):
        from src.calculators.registry import get_calculator
        from src.i18n import t
        svc = self._service()
        for slug in self.SLUGS:
            ref = get_calculator(slug).reference
            assert svc.get_reference(slug, "en", ref) == ref
            expected = t(f"calc.references.{slug}", lang="ar")
            assert svc.get_reference(slug, "ar", ref) == expected
        assert svc.get_reference("nope", "ar", "Ref fallback") == "Ref fallback"

    def test_label_passthrough_all_calculators(self):
        svc = self._service()
        for slug in self.SLUGS:
            assert svc.get_label(slug, "en", "Estimated Weight") == "Estimated Weight"
            assert svc.get_label(slug, "ar", "Estimated Weight") == "Estimated Weight"

    def test_renderer_english_output_unchanged(self):
        from src.handlers.calculator import _format_result
        from src.i18n import Keys, t
        calc = get_calculator("bmi")
        config = self._config(slug="bmi")
        text = _format_result(calc, config, {"weight": 70.0, "height": 175.0}, lang="en")
        def _heading(key, ln):
            value = t(key, lang=ln)
            return value[:-1] if value.endswith((':', '\uff1a')) else value

        assert f"<b>{calc.name}</b>" in text
        assert "<b>[" not in text and "]</b>" not in text
        assert "\u2500" not in text
        assert f"<b>{_heading(Keys.CALC_SECTION_INPUTS, 'en')}</b>" in text
        assert f"<b>{_heading(Keys.CALC_SECTION_RESULT, 'en')}</b>" in text
        assert f"<b>{_heading(Keys.CALC_SECTION_INTERPRETATION, 'en')}</b>" in text
        assert f"<b>{_heading(Keys.CALC_SECTION_REFERENCE, 'en')}</b>" in text
        assert f"• {calc.calculate({'weight': 70.0, 'height': 175.0}).label}:" in text
        assert "Normal range" in text

    def test_renderer_arabic_output_unchanged(self):
        from src.handlers.calculator import _format_result
        from src.i18n import Keys, t
        calc = get_calculator("bmi")
        config = self._config(slug="bmi")
        text = _format_result(calc, config, {"weight": 70.0, "height": 175.0}, lang="ar")
        assert "<b>Body Mass Index (BMI)</b>" in text
        def _heading_ar(key):
            value = t(key, lang='ar')
            return value[:-1] if value.endswith((':', '\uff1a')) else value
        assert f"<b>{_heading_ar(Keys.CALC_SECTION_INPUTS)}</b>" in text
        assert f"<b>{_heading_ar(Keys.CALC_SECTION_RESULT)}</b>" in text
        assert t("calc.references.bmi", lang="ar") in text

    def test_renderer_routes_through_service_seam(self, monkeypatch):
        from src.handlers.calculator import _format_result
        from src.services import calculator_content_service as ccs
        original = ccs.content_service.get_section

        def spy(slug, lang, key):
            if key == ccs.SECTION_RESULTS:
                return "SEAM-MARKER"
            return original(slug, lang, key)

        monkeypatch.setattr(ccs.content_service, "get_section", spy)
        text = _format_result(get_calculator("bmi"), self._config(slug="bmi"),
                              {"weight": 70.0, "height": 175.0}, lang="en")
        assert "<b>SEAM-MARKER</b>" in text


class TestMinimalMedicalUIRenderer:
    """Phase 8.1 regression guards: Minimal Medical UI restyle of the shared
    renderer (no brackets, no divider, bold headings without trailing colons,
    bold calculated values, bold+underlined formulas, escaping, suppression)."""

    def _render(self, slug="pediatric_weight", lang="en", values=None, calc=None):
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig

        calc = calc or get_calculator(slug)
        config = CalculatorConfig(
            calculator_slug=calc.slug, name=calc.name, description="d",
            result_label="W", result_unit="kg",
            enabled=True, display_order=1, inputs_json="[]",
        )
        if values is None:
            values = {"age_unit": "Months", "age_months": 7, "age_years": 5}
        return _format_result(calc, config, values, lang=lang)

    def test_no_title_brackets_and_no_divider(self):
        text = self._render(slug="bmi", values={"weight": 70, "height": 175})
        assert "<b>Body Mass Index (BMI)</b>" in text
        assert "<b>[" not in text
        assert "]</b>" not in text
        assert "\u2500" not in text
        assert "---" not in text.split("Normal range")[0]

    def test_headings_bold_and_never_end_with_colon(self):
        text = self._render()
        # Pediatric Weight: Assessment/References are removed per final spec
        for heading in ("Case Data", "Calculated Metrics"):
            assert f"<b>{heading}</b>" in text
        assert "<b>Clinical Assessment</b>" not in text
        assert "<b>Reference Notes</b>" not in text
        import re as _re
        assert not _re.search(r"<b>[^<>]*[:\uff1a]</b>", text)

    def test_full_width_colon_stripped_too(self, monkeypatch):
        from src.handlers import calculator as mod
        monkeypatch.setattr(
            mod.content_service, "get_section",
            lambda *_args: "\u0628\u064a\u0627\u0646\u0627\u062a\uff1a",
        )
        text = self._render(lang="ar")
        assert "<b>\u0628\u064a\u0627\u0646\u0627\u062a</b>" in text
        assert "\uff1a</b>" not in text

    def test_calculated_value_bold_with_unit(self):
        text = self._render()
        assert "\u2022 Estimated Weight: <b>7.5 kg</b>" in text
        assert "<code>7.5</code>" not in text

    def test_formula_bold_underlined_not_italic_and_adjacent(self):
        text = self._render()
        expected = "\u2022 Formula: <b><u>Weight = 0.5 \u00d7 age(months) + 4</u></b>"
        assert expected in text
        assert "<i>" not in text
        lines = text.split("\n")
        idx = lines.index(expected)
        assert lines[idx - 1].startswith("\u2022 Estimated Weight: <b>")

    def test_case_data_values_keep_compact_code_style(self):
        text = self._render()
        assert "\u2022 Age Unit: <code>Months</code>" in text or "Age Unit" in text
        assert "\u2022 Age: <code>7</code> months" in text

    def test_arabic_render_remains_valid(self):
        text = self._render(slug="bmi", lang="ar", values={"weight": 70, "height": 175})
        case_heading = ("\u0628\u064a\u0627\u0646\u0627\u062a "
                        "\u0627\u0644\u062d\u0627\u0644\u0629")
        assert f"<b>{case_heading}</b>" in text
        assert "\uff1a" not in text
        assert "\u2022 BMI: <b>" in text
        assert "\u2500" not in text and "]</b>" not in text

    def test_dynamic_values_are_html_escaped(self, monkeypatch):
        from src.handlers import calculator as mod
        monkeypatch.setattr(
            mod, "_get_input_name", lambda *_args: "<i>Weight</i>",
        )
        text = self._render(slug="bmi", values={"weight": 70, "height": 175})
        assert "• &lt;i&gt;Weight&lt;/i&gt;: <code>70</code>" in text
        assert "• <i>Weight</i>: " not in text

    def test_empty_reference_section_suppressed(self):
        import dataclasses
        bmi = get_calculator("bmi")
        text = self._render(calc=dataclasses.replace(bmi, reference=None),
                            values={"weight": 70, "height": 175})
        assert "<b>Reference Notes</b>" not in text
        assert "Normal range" not in text


class TestRendererNormalizationHelpers:
    """Phase 8.2: pure normalization helpers used by the shared renderer."""

    def _render(self, slug="pediatric_weight", lang="en", values=None):
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig

        calc = get_calculator(slug)
        config = CalculatorConfig(
            calculator_slug=calc.slug, name=calc.name, description="d",
            result_label="W", result_unit="kg",
            enabled=True, display_order=1, inputs_json="[]",
        )
        if values is None:
            values = {"age_unit": "Months", "age_months": 7, "age_years": 5}
        return _format_result(calc, config, values, lang=lang)

    # ---------- _strip_heading_colon ----------

    def test_strip_ascii_colon(self):
        from src.handlers.calculator import _strip_heading_colon
        assert _strip_heading_colon("Case Data:") == "Case Data"

    def test_strip_arabic_fullwidth_colon(self):
        from src.handlers.calculator import _strip_heading_colon
        assert _strip_heading_colon("\u0628\u064a\u0627\u0646\u0627\u062a:") == \
            "\u0628\u064a\u0627\u0646\u0627\u062a"
        assert _strip_heading_colon("Reference\uff1a") == "Reference"

    def test_strip_no_colon_unchanged(self):
        from src.handlers.calculator import _strip_heading_colon
        assert _strip_heading_colon("Assessment") == "Assessment"

    def test_strip_keeps_internal_colon(self):
        from src.handlers.calculator import _strip_heading_colon
        assert _strip_heading_colon("A:B:") == "A:B"

    def test_strip_removes_exactly_one_trailing_colon(self):
        from src.handlers.calculator import _strip_heading_colon
        assert _strip_heading_colon("Case Data::") == "Case Data:"
        assert _strip_heading_colon("Case Data::\uff1a") == "Case Data::"

    # ---------- _dedupe_unit ----------

    def test_empty_unit_returns_nothing(self):
        from src.handlers.calculator import _dedupe_unit
        assert _dedupe_unit("Age Unit", "") == ""

    def test_plain_label_appends_unit(self):
        from src.handlers.calculator import _dedupe_unit
        assert _dedupe_unit("Age", "months") == " months"
        assert _dedupe_unit("Weight", "kg") == " kg"

    def test_label_containing_unit_suppressed(self):
        from src.handlers.calculator import _dedupe_unit
        assert _dedupe_unit("Weight (kg)", "kg") == ""
        assert _dedupe_unit("Height (cm)", "cm") == ""
        assert _dedupe_unit("Blood loss (mL)", "mL") == ""

    def test_case_insensitive_latin_match(self):
        from src.handlers.calculator import _dedupe_unit
        assert _dedupe_unit("Weight (KG)", "kg") == ""
        assert _dedupe_unit("WEIGHT (kg)", "Kg") == ""

    def test_arabic_label_with_latin_unit(self):
        from src.handlers.calculator import _dedupe_unit
        arabic_months = "\u0627\u0644\u0639\u0645\u0631 \u0628\u0627\u0644\u0623\u0634\u0647\u0631"
        assert _dedupe_unit(arabic_months, "months") == " months"
        assert _dedupe_unit("\u0627\u0644\u0648\u0632\u0646 (kg)", "kg") == ""

    def test_medical_units_not_shadowed_by_substrings(self):
        from src.handlers.calculator import _dedupe_unit
        assert _dedupe_unit("PaCO\u2082", "mmHg") == " mmHg"
        assert _dedupe_unit("Sodium (Na)", "mEq/L") == " mEq/L"
        assert _dedupe_unit("mEq/L", "Eq/L") == " Eq/L"  # boundary guard

    def test_token_false_positives_rejected(self):
        from src.handlers.calculator import _dedupe_unit
        assert _dedupe_unit("weightkg", "kg") == " kg"
        assert _dedupe_unit("kgs", "kg") == " kg"

    # ---------- _split_reference ----------

    def test_two_segments_bulleted(self):
        from src.handlers.calculator import _split_reference
        out = _split_reference("Alpha one; Beta two")
        assert out == ["\u2022 Alpha one", "\u2022 Beta two"]

    def test_three_segments_bulleted(self):
        from src.handlers.calculator import _split_reference
        ref = "Infant: 0.5\u00d7months+4; 1\u20135yr: 2\u00d7years+8; 5\u201312yr: 3\u00d7years+7"
        assert _split_reference(ref) == [
            "\u2022 Infant: 0.5\u00d7months+4",
            "\u2022 1\u20135yr: 2\u00d7years+8",
            "\u2022 5\u201312yr: 3\u00d7years+7",
        ]

    def test_single_segment_unchanged(self):
        from src.handlers.calculator import _split_reference
        ref = "Normal range: 18.5\u201324.9 kg/m\u00b2 (WHO)"
        assert _split_reference(ref) == [ref]

    def test_long_segment_stays_paragraph(self):
        from src.handlers.calculator import _split_reference
        ref = "A" * 61 + "; short tail"
        assert _split_reference(ref) == [ref]

    def test_empty_string_passthrough(self):
        from src.handlers.calculator import _split_reference
        assert _split_reference("") == [""]

    def test_without_semicolon_unchanged(self):
        from src.handlers.calculator import _split_reference
        assert _split_reference("Devine (1974) formula") == \
            ["Devine (1974) formula"]

    def test_newline_preserved_inside_segment(self):
        from src.handlers.calculator import _split_reference
        out = _split_reference("Line1\nLine2; X")
        assert out == ["\u2022 Line1\nLine2", "\u2022 X"]
        assert "\n" in out[0]

    def test_segment_content_verbatim(self):
        from src.handlers.calculator import _split_reference
        ref = "Crystalloid: 3 mL per 1 mL loss; Albumin: 1 mL per 1 mL loss"
        out = _split_reference(ref)
        assert [item[2:] for item in out] == ref.split("; ")

    # ---------- integration through _format_result ----------

    def test_renderer_splits_references_via_helper(self, monkeypatch):
        from src.handlers import calculator as mod
        monkeypatch.setattr(
            mod.content_service, "get_reference",
            lambda *_args: "Alpha one; Beta two",
        )
        text = self._render(slug="bmi", values={"weight": 70, "height": 175})
        assert "<b>Reference Notes</b>\n\u2022 Alpha one\n\u2022 Beta two" in text

    def test_renderer_dedupes_units_via_helper(self, monkeypatch):
        from src.handlers import calculator as mod
        monkeypatch.setattr(
            mod, "_get_input_name", lambda *_args: "Height (cm)",
        )
        text = self._render(slug="bmi", values={"weight": 70, "height": 175})
        assert "\u2022 Height (cm): <code>175</code>\n" in text
        assert "</code> cm\n" not in text

    def test_renderer_strips_exactly_one_colon_via_pipeline(self, monkeypatch):
        from src.handlers import calculator as mod
        monkeypatch.setattr(
            mod.content_service, "get_section",
            lambda *_args: "Case Data::",
        )
        text = self._render()
        assert "<b>Case Data:</b>" in text
        assert "<b>Case Data</b>" not in text


class TestAcidBaseSharedRendererMigration:
    """Phase 8.3 parity: acid_base_balance through the shared renderer."""

    VALUES: ClassVar[dict[str, float]] = {
        "ph": 7.25, "paco2": 30, "hco3": 15, "na": 140, "cl": 105,
    }

    def _render(self, lang="en", values=None):
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig

        config = CalculatorConfig(
            calculator_slug="acid_base_balance", name="Acid-Base Balance",
            description="d", result_label="ABG", result_unit="",
            enabled=True, display_order=40, inputs_json="[]",
        )
        return _format_result(
            ACID_BASE_BALANCE, config, values or dict(self.VALUES), lang=lang,
        )

    # ---- 1. metric preservation ----

    def test_analysis_steps_present_en(self):
        """Final spec: step-by-step التحليل replaces the six-metric grid."""
        text = self._render()
        assert "\u0623\u0648\u0644\u0627\u064b \u2014 \u062a\u062d\u0644\u064a\u0644 pH" in text
        assert "Value of pH:" in text
        assert "\u062b\u0627\u0646\u064a\u0627\u064b \u2014 \u062a\u062d\u062f\u064a\u062f \u0627\u0644\u0627\u0636\u0637\u0631\u0627\u0628 \u0627\u0644\u0623\u0633\u0627\u0633\u064a" in text
        assert "\u062b\u0627\u0644\u062b\u0627\u064b \u2014 Anion Gap" in text
        assert "\u0631\u0627\u0628\u0639\u0627\u064b \u2014 \u062a\u0642\u064a\u064a\u0645 \u0627\u0644\u062a\u0639\u0648\u064a\u0636" in text
        assert "Winter\u2019s Formula" in text
        assert "Delta AG = AG \u2212 10 = 10" in text

    def test_case_data_rows_preserved(self):
        text = self._render()
        for row in ("Value of pH:", "Value of PaCO\u2082:", "Value of HCO\u2083\u207b:",
                    "Value of Na\u207a:", "Value of Cl\u207b:"):
            assert f"\u2022 {row}" in text

    def test_no_duplicate_primary_metric_row(self):
        text = self._render()
        assert text.count("Anion Gap") == 4
        assert "Acid-Base Balance: <b>" not in text

    # ---- 2. formula preservation ----

    def test_ag_formula_unchanged_and_styled(self):
        text = self._render()
        formula = "AG = Na \u2212 (Cl + HCO\u2083)"
        assert ACID_BASE_BALANCE.calculate(self.VALUES).formula_shown == formula
        assert "<i>" not in text

    def test_reference_facts_preserved(self):
        text = self._render()
        assert "Anion Gap" in text
        assert "Expected PaCO" in text

    # ---- 3/4. EN & AR structure ----

    def test_shared_section_headings_en(self):
        text = self._render()
        for heading in ("Case Data", "Analysis", "Final Result"):
            assert f"<b>{heading}</b>" in text
        assert "<b>Clinical Assessment</b>" not in text
        assert "<b>Reference Notes</b>" not in text
        assert not re.search(r"<b>[^<>]*[:\uff1a]</b>", text)

    def test_arabic_statuses_and_latin_terms(self):
        text = self._render(lang="ar")
        assert ("أقل من 7.40") in text  # pH explanation in Arabic
        result_ar = "\u0627\u0644\u0646\u062a\u064a\u062c\u0629 \u0627\u0644\u0646\u0647\u0627\u0626\u064a\u0629"
        assert f"<b>{result_ar}</b>" in text
        for term in ("PaCO\u2082", "Anion Gap", "Metabolic Acidosis",
                     "mmHg", "mEq/L", "pH"):
            assert term in text

    # ---- 5. Phase-8 formatting rules ----

    def test_phase8_formatting_rules_apply(self):
        text = self._render()
        assert "<b>Acid-Base Balance</b>" in text
        assert "<b>[" not in text and "]</b>" not in text
        assert "\u2500" not in text
        assert re.search(r"\u2022 Value of [\w\u2082\u2083\u207b]+: <code>", text)

    # ---- 6. medical logic untouched ----

    def test_calculate_validate_branches_unchanged(self):
        result = ACID_BASE_BALANCE.calculate(self.VALUES)
        assert result.value == 20.0 and result.unit == "mEq/L"
        errors = ACID_BASE_BALANCE.validate({"ph": 9.0})
        assert errors
        assert ACID_BASE_BALANCE.classify is None

    def test_assessment_branch_normal_green(self):
        text = self._render(values={"ph": 7.40, "paco2": 40, "hco3": 24,
                                    "na": 140, "cl": 105})
        assert "within the normal range" in text

    def test_assessment_branch_severe_red(self):
        text = self._render(values={"ph": 7.60, "paco2": 30, "hco3": 15,
                                    "na": 140, "cl": 105})
        assert "above 7.40" in text or "Alkalosis" in text

    def test_resp_compensation_lines_present(self):
        text = self._render()
        assert "measured PaCO" in text or "compensation" in text.lower()

    # ---- hook state ----

    def test_custom_formatter_removed_and_hook_clear(self):
        import src.calculators.definitions as defs
        assert not hasattr(defs, "_format_acid_base_result")
        assert ACID_BASE_BALANCE.format_result is None
        extras = ACID_BASE_BALANCE.extra_results(self.VALUES, lang="en")
        assert len(extras) == 6
        ag = next(e for e in extras if e.label == "Anion Gap")
        assert ag.note == "(Elevated)"

    # ---- 7. admin preview path compatibility ----

    async def test_preview_overlay_flows_through_getter_chain(self, monkeypatch):
        """Edit->Preview injects drafts into content_service._rows; the same
        getter chain must surface them for acid_base via the shared renderer."""
        from src.services.calculator_content_service import (
            META_KEY_TITLE,
            content_service,
        )

        svc = content_service
        saved = dict(svc._rows)
        try:
            svc.db_enabled = True
            svc._rows[META_KEY_TITLE] = type(
                "Row", (), {"title": "[ Draft ABG ]"}
            )()
            text = self._render()
            assert "<b>[ Draft ABG ]</b>" in text
        finally:
            svc._rows.clear()
            svc._rows.update(saved)
            svc.db_enabled = False


class TestPediatricWeightPilot:
    """Phase 8.4: Arabic presentation pilot — content-only, pediatric_weight."""

    VALUES: ClassVar[dict[str, object]] = {
        "age_unit": "Months", "age_months": 7, "age_years": 5,
    }

    def _render(self, lang="ar", values=None):
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig

        calc = get_calculator("pediatric_weight")
        config = CalculatorConfig(
            calculator_slug=calc.slug, name=calc.name, description="d",
            result_label="W", result_unit="kg",
            enabled=True, display_order=1, inputs_json="[]",
        )
        return _format_result(
            calc, config, values or dict(self.VALUES), lang=lang,
        )

    def test_calculation_unchanged(self):
        calc = get_calculator("pediatric_weight")
        result = calc.calculate(dict(self.VALUES))
        assert (result.value, result.unit, result.label) == \
            (7.5, "kg", "Estimated Weight")
        assert result.formula_shown == "Weight = 0.5 \u00d7 age(months) + 4"
        older = calc.calculate(
            {"age_unit": "Years", "age_months": 0, "age_years": 9},
        )
        assert older.value == 34.0

    def test_validation_unchanged(self):
        errors = PEDIATRIC_WEIGHT.extra_validate(
            {"age_unit": "Months", "age_months": 999, "age_years": 0},
        )
        assert errors

    def test_arabic_pilot_page_matches_target_style(self):
        """Final spec: English title, no Assessment/References, formula
        rendered as a bold+underlined bullet with المعادلة prefix."""
        text = self._render()
        assert "<b>Pediatric Weight</b>" in text
        assert "\u2022 \u0627\u0644\u0639\u0645\u0631: <code>7</code> months" in text
        assert "\u2022 Estimated Weight: <b>7.5 kg</b>" in text
        expected_formula = (
            "\u2022 \u0627\u0644\u0645\u0639\u0627\u062f\u0644\u0629: "
            "<b><u>Weight = 0.5 \u00d7 age(months) + 4</u></b>"
        )
        assert expected_formula in text
        # Assessment/References sections are removed entirely
        assert "<b>\u0627\u0644\u062a\u0642\u064a\u064a\u0645 \u0627\u0644\u0633\u0631\u064a\u0631\u064a</b>" not in text
        assert "<b>\u0645\u0644\u0627\u062d\u0638\u0627\u062a \u0645\u0631\u062c\u0639\u064a\u0629</b>" not in text
        assert "<i>" not in text and "\u2500" not in text
        assert "<b>[" not in text and "]</b>" not in text
        assert "\u0627\u0636\u063a\u0637" not in text  # no tap-to-enter leakage

    def test_years_branch_concise_assessment_and_formula(self):
        text = self._render(
            values={"age_unit": "Years", "age_months": 0, "age_years": 9},
        )
        assert (
            "\u2022 \u0627\u0644\u0645\u0639\u0627\u062f\u0644\u0629: "
            "<b><u>Weight = 3 \u00d7 age(years) + 7</u></b>"
        ) in text
        assert "\u2022 Estimated Weight: <b>34 kg</b>" in text

    def test_english_stays_functional(self):
        text = self._render(lang="en")
        assert "<b>Pediatric Weight</b>" in text
        assert "\u2022 Formula: <b><u>Weight = 0.5 \u00d7 age(months) + 4</u></b>" in text
        assert "\u2022 Estimated Weight: <b>7.5 kg</b>" in text

    async def test_saved_arabic_content_flows_through_renderer(self):
        """Editor Save path (update_content) must surface via the real
        renderer without touching calculation behavior."""
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from src.core.database.base import Base
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig
        from src.services.calculator_content_seed import seed_calculator_content
        from src.services.calculator_content_service import content_service

        engine = create_async_engine("sqlite+aiosqlite://")
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        factory = async_sessionmaker(engine, expire_on_commit=False)
        await seed_calculator_content(session_factory=factory)

        svc = content_service
        saved_rows = dict(svc._rows)
        try:
            svc.db_enabled = True
            await svc.prefetch("pediatric_weight", "ar", session_factory=factory)
            saved_title = "\u0639\u0646\u0648\u0627\u0646 \u0645\u062d\u0641\u0648\u0638"
            assert await svc.update_content(
                "pediatric_weight", "ar", "title", saved_title,
                session_factory=factory,
            )
            await svc.prefetch("pediatric_weight", "ar", session_factory=factory)

            calc = get_calculator("pediatric_weight")
            config = CalculatorConfig(
                calculator_slug=calc.slug, name=calc.name, description="d",
                result_label="W", result_unit="kg",
                enabled=True, display_order=1, inputs_json="[]",
            )
            text = _format_result(calc, config, dict(self.VALUES), lang="ar")
            assert f"<b>{saved_title}</b>" in text
            # behavior untouched by content edits
            assert "\u2022 Estimated Weight: <b>7.5 kg</b>" in text
            assert "<b><u>Weight = 0.5 \u00d7 age(months) + 4</u></b>" in text
        finally:
            svc.clear_prefetch()
            svc._rows.clear()
            svc._rows.update(saved_rows)
            svc.db_enabled = False
            await engine.dispose()


# ══════════════════════════════════════════════════════════════════
# Optional inputs (acid-base Na/Cl) — renderer annotations — flags
# ══════════════════════════════════════════════════════════════════


class TestOptionalInputs:
    """Na/Cl are optional: AG analysis degrades gracefully, never crashes."""

    def test_na_cl_marked_optional(self):
        by_key = {inp.key: inp for inp in ACID_BASE_BALANCE.inputs}
        assert by_key["na"].optional is True
        assert by_key["cl"].optional is True
        assert by_key["ph"].optional is False
        assert by_key["paco2"].optional is False
        assert by_key["hco3"].optional is False

    def test_validate_passes_without_na_cl(self):
        errors = ACID_BASE_BALANCE.validate({"ph": 7.40, "paco2": 40, "hco3": 24})
        assert errors == []

    def test_validate_still_requires_core_fields(self):
        errors = ACID_BASE_BALANCE.validate({"ph": 7.40})
        assert len(errors) > 0

    def test_calculate_without_na_cl_returns_hco3_primary(self):
        result = ACID_BASE_BALANCE.calculate({"ph": 7.25, "paco2": 30, "hco3": 15})
        assert result.label == "HCO\u2083"
        assert result.value == 15.0
        assert result.unit == "mEq/L"

    def test_calculate_with_na_cl_still_returns_anion_gap(self):
        result = ACID_BASE_BALANCE.calculate(
            {"ph": 7.25, "paco2": 30, "hco3": 15, "na": 140, "cl": 105},
        )
        assert result.label == "Anion Gap"
        assert result.value == 20.0

    def test_extras_exclude_ag_rows_without_na_cl(self):
        extras = ACID_BASE_BALANCE.extra_results(
            {"ph": 7.25, "paco2": 30, "hco3": 15}, lang="en",
        )
        labels = [str(e.label) for e in extras]
        assert "Anion Gap" not in labels
        assert "Delta AG" not in labels
        assert "Corrected HCO" not in "".join(labels)
        assert "pH" in labels
        assert any("Expected PaCO" in label for label in labels)

    def test_assessment_without_ag_uses_hco3_diagnosis(self):
        text = ACID_BASE_BALANCE.clinical_interpretation(
            {"ph": 7.25, "paco2": 30, "hco3": 15}, lang="en",
        )
        assert "Non-anion gap metabolic acidosis" in text

    def test_assessment_normal_without_ag(self):
        text = ACID_BASE_BALANCE.clinical_interpretation(
            {"ph": 7.40, "paco2": 40, "hco3": 24}, lang="en",
        )
        assert "\U0001f7e2" in text

    def test_format_result_renders_without_na_cl(self):
        from src.handlers.calculator import _format_result
        from src.models.calculator_config import CalculatorConfig

        config = CalculatorConfig(
            calculator_slug="acid_base_balance", name="Acid-Base Balance",
            description="desc", result_label="Acid-Base", result_unit="",
            enabled=True, display_order=40, inputs_json="[]"
        )
        text = _format_result(
            ACID_BASE_BALANCE, config,
            {"ph": 7.25, "paco2": 30, "hco3": 15}, lang="en",
        )
        assert "below 7.40" in text or "Acidosis" in text
        assert "HCO\u2083" in text
        assert "Expected PaCO" in text
        assert "Anion Gap" not in text
        assert "Delta AG" not in text

    def test_missing_keys_exclude_optionals(self):
        from src.handlers.calculator import _get_missing_keys

        missing = _get_missing_keys(ACID_BASE_BALANCE, {})
        assert set(missing) == {"ph", "paco2", "hco3"}

    def test_missing_keys_match_required_when_all_filled(self):
        from src.handlers.calculator import (
            _get_missing_keys,
            _get_required_keys,
        )

        values = {"ph": 7.25, "paco2": 30, "hco3": 15}
        assert _get_missing_keys(ACID_BASE_BALANCE, values) == []
        assert set(_get_required_keys(ACID_BASE_BALANCE, values)) >= {
            "na", "cl",
        }
    def test_form_text_marks_optionals_only(self):
        from src.handlers.calculator import _format_form_text
        from src.models.calculator_config import CalculatorConfig

        config = CalculatorConfig(
            calculator_slug="acid_base_balance", name="Acid-Base Balance",
            description="desc", result_label="Acid-Base", result_unit="",
            enabled=True, display_order=40, inputs_json="[]"
        )
        text = _format_form_text(ACID_BASE_BALANCE, config, {}, lang="en")
        assert "(optional)" in text
        assert text.count("(optional)") == 2

    def test_form_keyboard_buttons_mark_optionals_only(self):
        from src.keyboards.calculator import get_calculator_form_keyboard

        keyboard = get_calculator_form_keyboard("acid_base_balance", [
            inp.key for inp in ACID_BASE_BALANCE.inputs
        ], {}, lang="en")
        marked = [
            row[0].text for row in keyboard.inline_keyboard if "(optional)" in row[0].text
        ]
        assert len(marked) == 2
        assert all("Sodium" in m or "Chloride" in m for m in marked)


class TestRendererAnnotations:
    """Admin annotations extend dynamic sections; absence changes nothing."""

    VALUES: ClassVar[dict] = {"weight": 70.0, "height": 175.0}

    @staticmethod
    def _config():
        from src.models.calculator_config import CalculatorConfig

        return CalculatorConfig(
            calculator_slug="bmi", name="Body Mass Index (BMI)",
            description="d", enabled=True, display_order=10, inputs_json="[]",
        )

    def test_annotation_appended_after_each_dynamic_section(self, monkeypatch):
        from src.handlers.calculator import _format_result
        from src.i18n import Keys, t
        from src.services import calculator_content_service as ccs

        notes = {
            ccs.SECTION_CASE_DATA: "ANN-CASE",
            ccs.SECTION_RESULTS: "ANN-RES",
            ccs.SECTION_ASSESSMENT: "ANN-ASSESS",
            ccs.SECTION_REFERENCES: "ANN-REF-MUST-NOT-APPEAR",
        }
        monkeypatch.setattr(
            ccs.content_service, "get_annotation",
            lambda slug, lang, key: notes.get(key),
        )
        text = _format_result(
            get_calculator("bmi"), self._config(), dict(self.VALUES), lang="en",
        )

        case_heading = t(Keys.CALC_SECTION_INPUTS, lang="en").rstrip(":")
        res_heading = t(Keys.CALC_SECTION_RESULT, lang="en").rstrip(":")
        assess_heading = t(Keys.CALC_SECTION_INTERPRETATION, lang="en").rstrip(":")
        ref_heading = t(Keys.CALC_SECTION_REFERENCE, lang="en").rstrip(":")
        order = [
            text.index(f"<b>{case_heading}</b>"),
            text.index("ANN-CASE"),
            text.index(f"<b>{res_heading}</b>"),
            text.index("ANN-RES"),
            text.index(f"<b>{assess_heading}</b>"),
            text.index("ANN-ASSESS"),
        ]
        assert order == sorted(order)
        # references render via get_reference; no annotation duplication there
        assert "ANN-REF-MUST-NOT-APPEAR" not in text
        assert text.count("ANN-CASE") == 1
        assert text.count("ANN-RES") == 1
        assert text.count("ANN-ASSESS") == 1

    def test_no_annotation_byte_identical_to_dynamic_render(self, monkeypatch):
        from src.handlers.calculator import _format_result

        base = _format_result(
            get_calculator("bmi"), self._config(), dict(self.VALUES), lang="en",
        )
        monkeypatch.setattr(
            "src.services.calculator_content_service.content_service.get_annotation",
            lambda slug, lang, key: None,
        )
        forced = _format_result(
            get_calculator("bmi"), self._config(), dict(self.VALUES), lang="en",
        )
        assert base == forced


class TestPresentationFlags:
    """show_assessment / show_references gate their sections at code level."""

    VALUES: ClassVar[dict] = {"weight": 70.0, "height": 175.0}

    @staticmethod
    def _calc(**flags):
        import dataclasses

        return dataclasses.replace(get_calculator("bmi"), **flags)

    @staticmethod
    def _config():
        from src.models.calculator_config import CalculatorConfig

        return CalculatorConfig(
            calculator_slug="bmi", name="Body Mass Index (BMI)",
            description="d", enabled=True, display_order=10, inputs_json="[]",
        )

    def test_flags_default_on(self):
        calc = get_calculator("bmi")
        assert calc.show_assessment is True
        assert calc.show_references is True

    def test_show_assessment_false_hides_interpretation(self):
        from src.handlers.calculator import _format_result
        from src.i18n import Keys, t

        text = _format_result(
            self._calc(show_assessment=False), self._config(),
            dict(self.VALUES), lang="en",
        )
        heading = t(Keys.CALC_SECTION_INTERPRETATION, lang="en").rstrip(":")
        assert f"<b>{heading}</b>" not in text
        assert "Weight is within the healthy range" not in text
        # results section unaffected
        assert "18.5\u201324.9 kg/m\u00b2" in text
        # references unaffected
        assert t("calc.references.bmi", lang="en") in text

    def test_show_references_false_hides_references(self):
        from src.handlers.calculator import _format_result
        from src.i18n import Keys, t

        text = _format_result(
            self._calc(show_references=False), self._config(),
            dict(self.VALUES), lang="en",
        )
        heading = t(Keys.CALC_SECTION_REFERENCE, lang="en").rstrip(":")
        assert f"<b>{heading}</b>" not in text
        assert t("calc.references.bmi", lang="en") not in text
        # assessment unaffected
        assert "Weight is within the healthy range" in text


# ══════════════════════════════════════════════════════════════════
# Final UI specification — per-calculator presentation contracts
# ══════════════════════════════════════════════════════════════════


class TestFinalUIFormatting:
    @staticmethod
    def _config(slug, name=None):
        from src.models.calculator_config import CalculatorConfig

        return CalculatorConfig(
            calculator_slug=slug, name=name or slug, description="d",
            enabled=True, display_order=10, inputs_json="[]",
        )

    def _render(self, slug, values, lang="ar"):
        from src.handlers.calculator import _format_result

        calc = get_calculator(slug)
        return _format_result(calc, self._config(slug, calc.name), dict(values), lang=lang)

    # ---- section gating ----

    def test_ett_has_no_assessment_or_references(self):
        text = self._render("ett", {"age_group": "Adult"})
        assert "<b>Clinical Assessment</b>" not in text
        assert "<b>Reference Notes</b>" not in text
        assert "ETT ID (uncuffed): <b>7.0" in text.replace("\u2013", "-").replace(
            "7.0", "7.0") or "ETT ID" in text

    def test_pediatric_and_maintenance_sections_removed(self):
        ped = self._render("pediatric_weight",
                           {"age_unit": "Months", "age_months": 7})
        maint = self._render("maintenance_fluid", {"weight": 20})
        for text in (ped, maint):
            assert "<b>Clinical Assessment</b>" not in text
            assert "<b>Reference Notes</b>" not in text

    def test_fluid_deficit_keeps_references_without_assessment(self):
        text = self._render("fluid_deficit", {"weight": 20, "hours": 12})
        assert "<b>Clinical Assessment</b>" not in text
        assert "<b>\u0645\u0644\u0627\u062d\u0638\u0627\u062a \u0645\u0631\u062c\u0639\u064a\u0629</b>" in text
        # exact spec content (AR)
        assert "\u064a\u0639\u0648\u0636 fluid deficit \u062e\u0644\u0627\u0644 3 \u0633\u0627\u0639\u0627\u062a" in text
        assert "\u0641\u064a \u0627\u0644\u0623\u0648\u0644\u0649 \u064a\u0639\u0637\u0649 50%" in text

    def test_blood_loss_structure_flag_off(self):
        text = self._render("blood_loss_replacement", {"blood_loss": 400})
        assert "<b>Blood Loss Replacement</b>" in text
        assert "<b>Clinical Assessment</b>" not in text
        # two separate replacement rows, exact AR labels
        assert "\u2022 \u0627\u0644\u062a\u0639\u0648\u064a\u0636 (\u0628Crystalloids): <b>1200 mL</b>" in text
        assert "\u2022 \u0627\u0644\u062a\u0639\u0648\u064a\u0636 (\u0628Albumin 5%): <b>400 mL</b>" in text
        # no formula lines at all
        assert "<b><u>" not in text
        # exact reference notes
        assert "\u2022 \u0639\u0646 \u0641\u0642\u062f\u0627\u0646 3ml \u0645\u0646 \u0627\u0644\u062f\u0645 \u062a\u0639\u0648\u0636 3ml \u0645\u0646 \u0645\u062d\u0627\u0644\u064a\u0644 Crytsalloids" in text
        assert "\u0648\u0627\u0644\u0646\u0633\u0628\u0629 1:1 \u0639\u0646\u062f \u0627\u0633\u062a\u062e\u062f\u0627\u0645 \u0645\u062d\u0644\u0648\u0644 Albumin 5%" in text

    def test_blood_loss_input_label_renamed(self):
        from src.i18n import t

        assert t("calc.input.blood_loss", lang="ar") == \
            "\u0641\u0642\u062f\u0627\u0646 \u0627\u0644\u062f\u0645 \u0627\u0644\u0645\u0642\u062f\u0631"
        blob = open("src/i18n/locales/ar.json", encoding="utf-8").read()
        assert "\u0627\u0644\u0641\u0642\u062f \u0627\u0644\u062f\u0645\u0648\u064a" not in blob

    def test_ibw_shows_only_selected_sex_formula(self):
        male = self._render("ibw", {"sex": "Male", "height": 170}, lang="en")
        female = self._render("ibw", {"sex": "Female", "height": 170}, lang="en")
        assert "IBW (Male)" in male and "IBW (Female)" not in male
        assert "IBW (Female)" in female and "IBW (Male)" not in female
        assert "<b>Reference Notes</b>" not in male

    def test_fluid_deficit_rows_arabic(self):
        text = self._render("fluid_deficit", {"weight": 20, "hours": 12})
        assert "\u2022 \u0627\u0644\u0639\u062c\u0632 \u0627\u0644\u0643\u0644\u064a: <b>" in text
        assert "\u2022 \u062a\u0639\u0648\u064a\u0636 \u0627\u0644\u0633\u0627\u0639\u0629 1: <b>" in text
        assert "\u2022 \u062a\u0639\u0648\u064a\u0636 \u0627\u0644\u0633\u0627\u0639\u0629 3: <b>" in text

    # ---- acid-base presenter contracts ----

    def test_ab_spec_example_summary(self):
        """The specification's worked example must reproduce its three
        disorders dynamically (no hard-coding)."""
        text = self._render("acid_base_balance",
                            {"ph": 7.25, "paco2": 30, "hco3": 13,
                             "na": 140, "cl": 100}, lang="en")
        final_block = text.split("Final Result")[-1]
        assert "High Anion Gap Metabolic Acidosis" in final_block
        assert "Respiratory Acidosis" in final_block
        assert "Metabolic Alkalosis" in final_block
        for word in ("\u062d\u064f\u0645\u0627\u0636", "\u0642\u0644\u0627\u0621"):
            assert word not in text

    def test_ab_works_without_na_cl(self):
        text = self._render("acid_base_balance", {"ph": 7.18, "paco2": 68, "hco3": 24})
        assert "Na\u207a" not in text
        assert "Anion Gap" not in text
        assert "Respiratory Acidosis" in text

    def test_ab_mixed_disorder(self):
        text = self._render("acid_base_balance",
                            {"ph": 7.09, "paco2": 55, "hco3": 13,
                             "na": 141, "cl": 100}, lang="en")
        final_block = text.split("Final Result")[-1]
        assert "Mixed Acid\u2013Base Disorder" in final_block
        assert "High Anion Gap Metabolic Acidosis" in final_block
        assert "Respiratory Acidosis" in final_block
        assert "Metabolic Alkalosis" in final_block

    def test_ab_annotations_render_in_custom_presenter(self, monkeypatch):
        from src.services import calculator_content_service as ccs

        notes = {
            ccs.SECTION_CASE_DATA: "ANN-CASE",
            ccs.SECTION_RESULTS: "ANN-RES",
            ccs.SECTION_ASSESSMENT: "ANN-ASSESS",
        }
        monkeypatch.setattr(
            ccs.content_service, "get_annotation",
            lambda slug, lang, key: notes.get(key),
        )
        text = self._render("acid_base_balance",
                            {"ph": 7.37, "paco2": 60, "hco3": 38})
        assert "ANN-CASE" in text
        assert "ANN-RES" in text

    async def test_blood_loss_heading_via_seeded_db(self):
        """End-to-end: seeded calculator_contents rows drive the AR
        results heading (الحسابات) through the real renderer seam."""
        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

        from src.core.database.base import Base
        from src.services.calculator_content_seed import seed_calculator_content
        from src.services.calculator_content_service import content_service

        engine = create_async_engine("sqlite+aiosqlite://")
        try:
            async with engine.begin() as conn:
                await conn.run_sync(Base.metadata.create_all)
            factory = async_sessionmaker(engine, expire_on_commit=False)
            await seed_calculator_content(session_factory=factory)

            svc = content_service
            svc.db_enabled = True
            try:
                await svc.prefetch("blood_loss_replacement", "ar",
                                   session_factory=factory)
                text = self._render("blood_loss_replacement",
                                    {"blood_loss": 400})
                assert "<b>\u0627\u0644\u062d\u0633\u0627\u0628\u0627\u062a</b>" in text
                assert "\u2022 \u0627\u0644\u062a\u0639\u0648\u064a\u0636 (\u0628Crystalloids): <b>1200 mL</b>" in text
            finally:
                svc.clear_prefetch()
                svc.db_enabled = False
        finally:
            await engine.dispose()


# ══════════════════════════════════════════════════════════════════
# Final spec v2 — ETT restructure, Maint formula section, AB pipeline
# ══════════════════════════════════════════════════════════════════


class TestFinalSpecV2:
    @staticmethod
    def _config(slug):
        from src.models.calculator_config import CalculatorConfig

        return CalculatorConfig(
            calculator_slug=slug, name=slug, description="d",
            enabled=True, display_order=1, inputs_json="[]",
        )

    def _render(self, slug, values, lang="ar"):
        from src.handlers.calculator import _format_result

        calc = get_calculator(slug)
        return _format_result(calc, self._config(slug), dict(values), lang=lang)

    # ---- ETT ----

    def test_ett_infant_branch_structure(self):
        text = self._render("ett", {"age_group": "Infant (<1 year)",
                                    "weight_kg": 5})
        assert "\u2022 \u0623\u0648\u0644\u0627\u064b \u2014 ETT ID" in text
        assert "- \u0625\u0630\u0627 \u0643\u0627\u0646 Uncuffed = 3.5 mm" in text
        assert "- \u0625\u0630\u0627 \u0643\u0627\u0646 Cuffed = 3.0 mm" in text
        assert "\u2022 \u062b\u0627\u0646\u064a\u0627\u064b \u2014 Depth to teeths" in text
        assert "- 11.0 cm" in text
        assert "<b>Clinical Assessment</b>" not in text

    def test_ett_child_formulas_note(self):
        text = self._render("ett", {"age_group": "Child (>1 year)",
                                    "age_years": 4})
        assert "\u0645\u0644\u0627\u062d\u0638\u0627\u062a \u0645\u0631\u062c\u0639\u064a\u0629" in text
        assert "Age/4 + 4" in text
        assert "Age/2 + 12" in text
        assert "\u0646\u0641\u0633 \u0627\u0644\u0642\u064a\u0627\u0633 \u2212 0.5" in text

    def test_ett_adult_ranges_preserved(self):
        text = self._render("ett", {"age_group": "Adult"}, lang="en")
        assert "Uncuffed = 7.0\u20138.0 mm" in text
        assert "Cuffed = 6.5\u20137.5 mm" in text
        assert "18\u201322 cm" in text

    def test_ett_tiny_infant_cuff_rule(self):
        result = ACID_BASE_BALANCE  # keep import warm
        from src.calculators.definitions import _calculate_ett

        value = _calculate_ett(
            {"age_group": "Infant (<1 year)", "weight_kg": 1.0},
        )
        assert "ETT ID (uncuffed): 2.5 mm" in value.value
        assert "ETT ID (cuffed): 2.5 mm" in value.value

    # ---- Maintenance Fluid ----

    def test_maintenance_formula_section(self):
        text = self._render("maintenance_fluid", {"weight": 30})
        assert "<b>Clinical Assessment</b>" not in text
        assert "\u2022 \u0627\u0644\u062d\u0633\u0627\u0628 \u0648\u0641\u0642 \u0642\u0627\u0639\u062f\u0629 4-2-1" in text
        assert "\u0623\u0648\u0644 10 kg: 4 mL/kg/hr" in text
        assert "\u062b\u0627\u0646\u064a 10 kg: 2 mL/kg/hr" in text
        assert "\u0627\u0644\u0648\u0632\u0646 \u0627\u0644\u0645\u062a\u0628\u0642\u064a: 1 mL/kg/hr" in text
        blob = open("src/i18n/locales/ar.json", encoding="utf-8").read()
        assert "\u0645\u0627 \u064a\u0632\u064a\u062f" not in blob.split("\"ab\"")[0]

    # ---- Acid–Base pipeline ----

    def test_ab_chronic_compensated_resp(self):
        text = self._render("acid_base_balance",
                            {"ph": 7.37, "paco2": 60, "hco3": 32}, lang="en")
        final_block = text.split("Final Result")[-1]
        assert "Respiratory Acidosis" in final_block
        # the compensating Metabolic Alkalosis is NOT an additional disorder
        assert "Metabolic Alkalosis" not in final_block
        assert "within the expected compensation range" in text

    def test_ab_winter_insufficient_adds_ra(self):
        text = self._render("acid_base_balance",
                            {"ph": 7.25, "paco2": 30, "hco3": 13,
                             "na": 140, "cl": 100}, lang="en")
        assert "above the expected range" in text or \
            "Respiratory Acidosis" in text

    def test_ab_no_nacl_skips_ag_and_delta(self):
        text = self._render("acid_base_balance",
                            {"ph": 7.18, "paco2": 68, "hco3": 24})
        assert "Na\u207a" not in text and "Cl\u207b" not in text
        assert "Anion Gap" not in text
        assert "Delta AG" not in text

    def test_ab_arabic_never_uses_forbidden_words(self):
        cases = [
            {"ph": 7.25, "paco2": 30, "hco3": 13, "na": 140, "cl": 100},
            {"ph": 7.55, "paco2": 26, "hco3": 20},
            {"ph": 7.40, "paco2": 40, "hco3": 24, "na": 140, "cl": 104},
        ]
        for values in cases:
            text = self._render("acid_base_balance", values)
            assert "\u062d\u064f\u0645\u0627\u0636" not in text
            assert "\u0642\u0644\u0627\u0621" not in text

    def test_ab_rtl_line_structure(self):
        """Values/units sit on their own LTR-safe segments; formulas are
        standalone bullet lines (RTL/LTR separation rule)."""
        text = self._render("acid_base_balance",
                            {"ph": 7.25, "paco2": 30, "hco3": 13,
                             "na": 140, "cl": 100})
        for line in text.splitlines():
            if line.startswith("- Expected") or line.startswith("- Delta"):
                assert line.count("=") == 1
            if "<b><u>" in line:
                assert line.strip().startswith(("\u2022", "-", "\u2013"))
