"""Calculator definitions — formulas, inputs, and validation for each calculator.

Every calculator is a developer-defined, frozen CalculatorDef.  The admin
manages presentation metadata (name, description, inputs, result label)
through the CalculatorConfig model.  Formulas are never stored in the
database and never evaluated from user-supplied strings.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable


__all__ = [
    "ALL_CALCULATORS",
    "ACID_BASE_BALANCE",
    "BLOOD_LOSS_REPLACEMENT",
    "BMI",
    "CalculatorDef",
    "CalculatorInput",
    "CalculatorResult",
    "ETT",
    "FLUID_DEFICIT",
    "IBW",
    "MAINTENANCE_FLUID",
    "MAP",
    "PEDIATRIC_WEIGHT",
    "StatusClassification",
]


@dataclass(frozen=True)
class CalculatorInput:
    """Definition of a single input field for a calculator."""

    key: str
    name: str
    unit: str
    min_value: float
    max_value: float
    error_msg: str
    choices: list[str] | None = None
    choice_keys: dict[str, str] | None = None
    condition: dict[str, str] | None = None
    name_key: str | None = None
    optional: bool = False

    def range_hint(self) -> str:
        """Human-readable " (unit, min-max)" suffix for numeric field labels.

        Choice inputs have no numeric range and return an empty string.
        """
        if self.choices:
            return ""

        def fmt(x: float) -> str:
            return str(int(x)) if float(x).is_integer() else str(x)

        parts = [self.unit] if self.unit else []
        parts.append(f"{fmt(self.min_value)}\u2013{fmt(self.max_value)}")
        return f" ({', '.join(parts)})"


@dataclass(frozen=True)
class StatusClassification:
    """Clinical interpretation of a calculated result."""

    emoji: str
    text: str


@dataclass(frozen=True)
class CalculatorResult:
    """Result of a calculation.

    ``note`` is an optional, already-localized annotation rendered after the
    bold value (e.g. ``"— Acidemia"`` or ``"(Elevated)"``). It carries no
    markup and defaults to empty for all existing calculators.
    """

    value: float | str
    unit: str
    label: str
    formula_shown: str
    note: str = ""


@dataclass(frozen=True)
class CalculatorDef:
    """Complete definition of a medical calculator."""

    slug: str
    name: str
    description: str
    inputs: tuple[CalculatorInput, ...]
    calculate: Callable[[dict[str, Any]], CalculatorResult]
    display_order: int = 0
    extra_validate: Callable[[dict[str, Any]], str | None] | None = None
    classify: Callable[[dict[str, Any]], StatusClassification | None] | None = None
    reference: str | None = None
    format_result: Callable[..., str] | None = field(default=None, compare=False, hash=False, repr=False)
    extra_results: Callable[..., list[CalculatorResult]] | None = field(
        default=None, compare=False, hash=False, repr=False
    )
    clinical_interpretation: Callable[..., str | None] | None = field(default=None, compare=False, hash=False, repr=False)
    # ── Presentation flags (UI only — never affect computation) ──
    show_assessment: bool = True
    show_references: bool = True
    primary_in_results: bool = True
    formula_line: bool = True
    result_prefixes: bool = False
    # Structured payload (extra_results) fully owns the Results section —
    # the plain primary row would duplicate an extra metric.
    results_exclusive: bool = False

    def get_input(self, key: str) -> CalculatorInput | None:
        """Get input definition by key."""
        for inp in self.inputs:
            if inp.key == key:
                return inp
        return None

    def validate(self, values: dict[str, Any]) -> list[str]:
        """Validate all inputs. Returns list of error messages (empty if valid).

        Inputs with unmet conditions are skipped (they are not required).
        """
        errors: list[str] = []
        for inp in self.inputs:
            # Skip inputs whose conditions are not met
            if inp.condition is not None:
                if not all(values.get(k) == v for k, v in inp.condition.items()):
                    continue
            val = values.get(inp.key)
            if val is None:
                if inp.optional:
                    continue
                errors.append(f"{inp.name} is required.")
                continue
            if inp.choices is not None:
                if val not in inp.choices:
                    errors.append(inp.error_msg)
                continue
            try:
                fval = float(val)
            except (ValueError, TypeError):
                errors.append(f"{inp.name} must be a number.")
                continue
            if fval < inp.min_value or fval > inp.max_value:
                errors.append(inp.error_msg)
        return errors


# ══════════════════════════════════════════════════════════════════
# BMI Calculator
# ══════════════════════════════════════════════════════════════════


def _calculate_bmi(values: dict[str, Any]) -> CalculatorResult:
    weight = float(values["weight"])
    height_cm = float(values["height"])
    height_m = height_cm / 100.0
    bmi = weight / (height_m * height_m)
    return CalculatorResult(
        value=round(bmi, 1),
        unit="kg/m²",
        label="BMI",
        formula_shown="BMI = weight / height²",
    )


def _classify_bmi(values: dict[str, Any]) -> StatusClassification:
    weight = float(values["weight"])
    height_cm = float(values["height"])
    height_m = height_cm / 100.0
    bmi = weight / (height_m * height_m)
    if bmi < 18.5:
        return StatusClassification(emoji="🟠", text="Underweight")
    elif bmi < 25.0:
        return StatusClassification(emoji="🟢", text="Normal")
    elif bmi < 30.0:
        return StatusClassification(emoji="🟠", text="Overweight")
    else:
        return StatusClassification(emoji="🔴", text="Obese")


def _interp_bmi(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t
    weight = float(values["weight"])
    height_cm = float(values["height"])
    height_m = height_cm / 100.0
    bmi = weight / (height_m * height_m)
    if bmi < 18.5:
        return t(Keys.CALC_INTERP_BMI_UNDERWEIGHT, lang=lang)
    elif bmi < 25.0:
        return t(Keys.CALC_INTERP_BMI_NORMAL, lang=lang)
    elif bmi < 30.0:
        return t(Keys.CALC_INTERP_BMI_OVERWEIGHT, lang=lang)
    else:
        return t(Keys.CALC_INTERP_BMI_OBESE, lang=lang)


BMI = CalculatorDef(
    slug="bmi",
    name="Body Mass Index (BMI)",
    description="Calculate BMI from weight and height.",
    inputs=(
        CalculatorInput(
            key="weight", name="Weight", unit="kg",
            min_value=1.0, max_value=500.0,
            error_msg="Weight must be between 1 and 500 kg.",
            name_key="calc.input.weight",
        ),
        CalculatorInput(
            key="height", name="Height", unit="cm",
            min_value=20.0, max_value=300.0,
            error_msg="Height must be between 20 and 300 cm.",
            name_key="calc.input.height",
        ),
    ),
    calculate=_calculate_bmi,
    display_order=10,
    classify=_classify_bmi,
    reference="Normal range: 18.5–24.9 kg/m² (WHO)",
    clinical_interpretation=_interp_bmi,
)


# ══════════════════════════════════════════════════════════════════
# MAP Calculator
# ══════════════════════════════════════════════════════════════════


def _validate_map(values: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    try:
        sbp = float(values.get("sbp", 0))
        dbp = float(values.get("dbp", 0))
    except (ValueError, TypeError):
        return errors
    if dbp >= sbp:
        errors.append("Diastolic pressure must be less than systolic pressure.")
    return errors


def _calculate_map(values: dict[str, Any]) -> CalculatorResult:
    sbp = float(values["sbp"])
    dbp = float(values["dbp"])
    map_val = (sbp + 2 * dbp) / 3
    return CalculatorResult(
        value=round(map_val, 1),
        unit="mmHg",
        label="MAP",
        formula_shown="MAP = (SBP + 2 × DBP) / 3",
    )


def _classify_map(values: dict[str, Any]) -> StatusClassification:
    sbp = float(values["sbp"])
    dbp = float(values["dbp"])
    map_val = (sbp + 2 * dbp) / 3
    if map_val < 60:
        return StatusClassification(emoji="🔴", text="Critically Low")
    elif map_val < 70:
        return StatusClassification(emoji="🟠", text="Low")
    elif map_val <= 100:
        return StatusClassification(emoji="🟢", text="Normal")
    elif map_val <= 115:
        return StatusClassification(emoji="🟠", text="Elevated")
    else:
        return StatusClassification(emoji="🔴", text="High")


def _interp_map(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t
    sbp = float(values["sbp"])
    dbp = float(values["dbp"])
    map_val = (sbp + 2 * dbp) / 3
    if map_val < 60:
        return t(Keys.CALC_INTERP_MAP_CRITICALLY_LOW, lang=lang)
    elif map_val < 70:
        return t(Keys.CALC_INTERP_MAP_LOW, lang=lang)
    elif map_val <= 100:
        return t(Keys.CALC_INTERP_MAP_NORMAL, lang=lang)
    elif map_val <= 115:
        return t(Keys.CALC_INTERP_MAP_ELEVATED, lang=lang)
    else:
        return t(Keys.CALC_INTERP_MAP_HIGH, lang=lang)


MAP = CalculatorDef(
    slug="map",
    name="Mean Arterial Pressure (MAP)",
    description="Calculate MAP from systolic and diastolic blood pressure.",
    inputs=(
        CalculatorInput(
            key="sbp", name="Systolic Blood Pressure", unit="mmHg",
            min_value=40.0, max_value=300.0,
            error_msg="Systolic BP must be between 40 and 300 mmHg.",
            name_key="calc.input.sbp",
        ),
        CalculatorInput(
            key="dbp", name="Diastolic Blood Pressure", unit="mmHg",
            min_value=10.0, max_value=200.0,
            error_msg="Diastolic BP must be between 10 and 200 mmHg.",
            name_key="calc.input.dbp",
        ),
    ),
    calculate=_calculate_map,
    display_order=20,
    extra_validate=_validate_map,
    classify=_classify_map,
    reference="Normal range: 70–100 mmHg",
    clinical_interpretation=_interp_map,
)


# ══════════════════════════════════════════════════════════════════
# ETT Calculator
#
# Infants <1 year: ETT size by weight, depth = 6 + weight(kg)
# Children >1 year: uncuffed = age/4+4, cuffed = uncuffed-0.5
#   depth = age/2 + 12
# Adults: ID 7.0–8.0 mm, depth 18–22 cm
# ══════════════════════════════════════════════════════════════════


def _validate_ett(values: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    group = values.get("age_group", "")
    if group == "Infant (<1 year)":
        w = float(values.get("weight_kg", 0) or 0)
        if w <= 0:
            errors.append("Weight is required for infants.")
    elif group == "Child (>1 year)":
        a = float(values.get("age_years", 0) or 0)
        if a <= 0:
            errors.append("Age is required for children >1 year.")
    return errors


def _ett_components(values: dict[str, Any]) -> tuple[str, str, str, str]:
    """Shared ETT math for the calculator and the dedicated presenter.

    Returns ``(branch, uncuffed, cuffed, depth)`` as DISPLAY strings.
    Child/infant yield point estimates; adult yields the established
    reference ranges (7.0\u20138.0 / 6.5\u20137.5 / 18\u201322). Formulas unchanged.
    """
    group = values["age_group"]
    if group == "Infant (<1 year)":
        weight_kg = float(values["weight_kg"])
        weight_g = weight_kg * 1000
        if weight_g < 1500:
            ett_id = 2.5
        elif weight_g <= 3000:
            ett_id = 3.0
        else:
            ett_id = 3.5
        cuffed_id = ett_id - 0.5 if ett_id > 2.5 else ett_id
        return "infant", f"{ett_id}", f"{cuffed_id}", f"{round(6 + weight_kg, 1)}"
    if group == "Adult":
        return "adult", "7.0\u20138.0", "6.5\u20137.5", "18\u201322"
    age = float(values["age_years"])
    uncuffed = round(age / 4.0 + 4.0, 1)
    cuffed = round(uncuffed - 0.5, 1)
    depth = round(age / 2.0 + 12.0, 1)
    return "child", f"{uncuffed}", f"{cuffed}", f"{depth}"


_ETT_FORMULAS = {
    "infant": "Infant (<1 yr): size by weight, depth = 6 + weight(kg)",
    "adult": "Adult: standard reference ranges",
    "child": "Child (>1 yr): uncuffed = age/4+4, depth = age/2+12",
}


def _calculate_ett(values: dict[str, Any]) -> CalculatorResult:
    branch, uncuffed, cuffed, depth = _ett_components(values)
    lines = [
        f"ETT ID (uncuffed): {uncuffed} mm",
        f"ETT ID (cuffed): {cuffed} mm",
        f"Depth to teeth: {depth} cm",
    ]
    return CalculatorResult(
        value="\n".join(lines),
        unit="",
        label="ETT Size & Depth",
        formula_shown=_ETT_FORMULAS[branch],
    )


def _interp_ett(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t
    group = values.get("age_group", "")
    if group == "Infant (<1 year)":
        return t(Keys.CALC_INTERP_ETT_INFANT, lang=lang)
    elif group == "Adult":
        return t(Keys.CALC_INTERP_ETT_ADULT, lang=lang)
    else:
        return t(Keys.CALC_INTERP_ETT_CHILD, lang=lang)


ETT = CalculatorDef(
    slug="ett",
    name="ETT Size & Depth",
    description="Estimate endotracheal tube size and insertion depth.",
    inputs=(
        CalculatorInput(
            key="age_group", name="Patient Group", unit="",
            min_value=0, max_value=0,
            error_msg="Please select a patient group.",
            choices=["Infant (<1 year)", "Child (>1 year)", "Adult"],
            choice_keys={
                "Infant (<1 year)": "calc.choice.Infant (<1 year)",
                "Child (>1 year)": "calc.choice.Child (>1 year)",
                "Adult": "calc.choice.Adult",
            },
            name_key="calc.input.age_group",
        ),
        CalculatorInput(
            key="weight_kg", name="Weight", unit="kg",
            min_value=0.0, max_value=100.0,
            error_msg="Weight must be between 0.1 and 100 kg.",
            condition={"age_group": "Infant (<1 year)"},
            name_key="calc.input.weight_kg",
        ),
        CalculatorInput(
            key="age_years", name="Age", unit="years",
            min_value=0.0, max_value=18.0,
            error_msg="Age must be between 0.1 and 18 years.",
            condition={"age_group": "Child (>1 year)"},
            name_key="calc.input.age_years",
        ),
    ),
    calculate=_calculate_ett,
    display_order=30,
    extra_validate=_validate_ett,
    reference=(
        "• Formulas\n - For children > 1 year:\n"
        "  ID: Age/4 + 4\n  Depth: Age/2 + 12\n  Cuffed: same size − 0.5"
    ),
    clinical_interpretation=_interp_ett,
    show_assessment=False,
    show_references=True,
)


# ══════════════════════════════════════════════════════════════════
# IBW Calculator
#
# Formula: Devine (1974) — metric version
#   Male:   IBW = 50 + 0.91 × (height_cm − 152)
#   Female: IBW = 45.5 + 0.91 × (height_cm − 152)
# ══════════════════════════════════════════════════════════════════


def _calculate_ibw(values: dict[str, Any]) -> CalculatorResult:
    sex = values["sex"]
    height_cm = float(values["height"])
    if sex == "Male":
        ibw = 50.0 + 0.91 * (height_cm - 152.0)
        formula = "IBW (Male) = 50 + 0.91 × (H − 152)"
    else:
        ibw = 45.5 + 0.91 * (height_cm - 152.0)
        formula = "IBW (Female) = 45.5 + 0.91 × (H − 152)"
    return CalculatorResult(
        value=round(ibw, 1),
        unit="kg",
        label="IBW",
        formula_shown=formula,
    )


def _interp_ibw(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t
    sex = values.get("sex", "")
    if sex == "Male":
        return t(Keys.CALC_INTERP_IBW_MALE, lang=lang)
    else:
        return t(Keys.CALC_INTERP_IBW_FEMALE, lang=lang)


IBW = CalculatorDef(
    slug="ibw",
    name="Ideal Body Weight (IBW)",
    description="Calculate ideal body weight using the Devine formula.",
    inputs=(
        CalculatorInput(
            key="sex", name="Sex", unit="",
            min_value=0, max_value=0,
            error_msg="Please select Male or Female.",
            choices=["Male", "Female"],
            choice_keys={"Male": "calc.choice.Male", "Female": "calc.choice.Female"},
            name_key="calc.input.sex",
        ),
        CalculatorInput(
            key="height", name="Height", unit="cm",
            min_value=100.0, max_value=250.0,
            error_msg="Height must be between 100 and 250 cm.",
            name_key="calc.input.height",
        ),
    ),
    calculate=_calculate_ibw,
    display_order=50,
    reference="Devine (1974): Male = 50 + 0.91(H−152), Female = 45.5 + 0.91(H−152)",
    clinical_interpretation=_interp_ibw,
    show_references=False,
)


# ══════════════════════════════════════════════════════════════════
# Acid-Base Balance Analyzer
#
# Inputs: pH, PaCO2, HCO3, Na, Cl
# AG = Na − (Cl + HCO3)
# Expected PaCO2 = 1.5 × HCO3 + 8 ± 2
# Delta AG = AG − 10
# Corrected HCO3 = Delta AG + HCO3
# ══════════════════════════════════════════════════════════════════


def _validate_acid_base(values: dict[str, Any]) -> list[str]:
    return []


def _acid_base_metrics(values: dict[str, Any]) -> dict[str, Any]:
    """Derived acid-base numbers shared by the presentation producers.

    ``na``/``cl`` are OPTIONAL: when either is absent, AG-derived values
    (``ag``, ``delta_ag``, ``corrected_hco3``) are ``None`` and the
    Anion-Gap analysis is skipped downstream. Thresholds are unchanged.
    """
    ph = float(values["ph"])
    paco2 = float(values["paco2"])
    hco3 = float(values["hco3"])
    na = values.get("na")
    cl = values.get("cl")
    ag: float | None
    if na is None or cl is None:
        ag = None
        expected_paco2 = 1.5 * hco3 + 8.0
        return {
            "ph": ph, "paco2": paco2, "hco3": hco3,
            "ag": None, "expected_paco2": expected_paco2,
            "delta_ag": None, "corrected_hco3": None,
        }
    ag = float(na) - (float(cl) + hco3)
    expected_paco2 = 1.5 * hco3 + 8.0
    return {
        "ph": ph, "paco2": paco2, "hco3": hco3,
        "ag": ag, "expected_paco2": expected_paco2,
        "delta_ag": ag - 10.0,
        "corrected_hco3": (ag - 10.0) + hco3,
    }


def _acid_base_extras(
    values: dict[str, Any], lang: str = "en",
) -> list[CalculatorResult]:
    """Additional derived metrics for the shared renderer (Phase 8.3).

    Labels/units/wording mirror the former custom formatter verbatim;
    statuses come from the existing i18n keys.
    """
    from src.i18n import Keys, t

    m = _acid_base_metrics(values)

    if m["ph"] < 7.35:
        ph_key = Keys.CALC_AB_PH_ACIDEMIA
    elif m["ph"] > 7.45:
        ph_key = Keys.CALC_AB_PH_ALKALEMIA
    else:
        ph_key = Keys.CALC_AB_PH_NORMAL

    if m["ag"] is None:
        pass  # Na/Cl not provided — AG analysis skipped, thresholds untouched
    elif m["ag"] > 12:
        ag_interp = t(Keys.CALC_AB_AG_ELEVATED, lang=lang)
    elif m["ag"] < 8:
        ag_interp = t(Keys.CALC_AB_AG_LOW, lang=lang)
    else:
        ag_interp = t(Keys.CALC_AB_AG_NORMAL, lang=lang)

    def _fmt(x: float) -> str:
        return str(round(x, 1))

    rows: list[CalculatorResult] = [
        CalculatorResult(
            value=str(m["ph"]), unit="", label="pH",
            formula_shown="", note=f"— {t(ph_key, lang=lang)}",
        ),
    ]
    if m["ag"] is not None:
        rows.append(CalculatorResult(
            value=_fmt(m["ag"]), unit="mEq/L", label="Anion Gap",
            formula_shown="AG = Na − (Cl + HCO₃)",
            note=f"({ag_interp})",
        ))
    rows.extend([
        CalculatorResult(
            value=f"{_fmt(m['expected_paco2'])} ± 2", unit="mmHg",
            label="Expected PaCO₂", formula_shown="",
        ),
        CalculatorResult(
            value=_fmt(m["paco2"]), unit="mmHg",
            label="Measured PaCO₂", formula_shown="",
        ),
    ])
    if m["ag"] is not None:
        rows.extend([
            CalculatorResult(
                value=_fmt(m["delta_ag"]), unit="", label="Delta AG",
                formula_shown="",
            ),
            CalculatorResult(
                value=_fmt(m["corrected_hco3"]), unit="mEq/L",
                label="Corrected HCO₃⁻", formula_shown="",
            ),
        ])
    return rows


def _calculate_acid_base(values: dict[str, Any]) -> CalculatorResult:
    """Primary metric: Anion Gap when Na/Cl are provided, else HCO₃.

    Na/Cl are OPTIONAL — without them the AG is not computable and HCO₃
    (always required) becomes the labeled primary row. Thresholds and
    formulas are unchanged; extras skip their AG-derived rows.
    """
    hco3 = float(values["hco3"])
    na = values.get("na")
    cl = values.get("cl")
    if na is None or cl is None:
        return CalculatorResult(
            value=round(hco3, 1),
            unit="mEq/L",
            label="HCO₃",
            formula_shown="",
        )
    ag = float(na) - (float(cl) + hco3)
    return CalculatorResult(
        value=round(ag, 1),
        unit="mEq/L",
        label="Anion Gap",
        formula_shown="AG = Na − (Cl + HCO₃)",
    )


def _acid_base_assessment(values: dict[str, Any], lang: str = "en") -> str:
    """Clinical classification exactly as the former custom formatter built it."""
    from src.i18n import Keys, t

    m = _acid_base_metrics(values)

    if m["ph"] < 7.35:
        ph_key = Keys.CALC_AB_PH_ACIDEMIA
    elif m["ph"] > 7.45:
        ph_key = Keys.CALC_AB_PH_ALKALEMIA
    else:
        ph_key = Keys.CALC_AB_PH_NORMAL

    if m["paco2"] < (m["expected_paco2"] - 2):
        resp_status = t(Keys.CALC_AB_RESP_OVER, lang=lang)
    elif m["paco2"] > (m["expected_paco2"] + 2):
        resp_status = t(Keys.CALC_AB_RESP_UNDER, lang=lang)
    else:
        resp_status = t(Keys.CALC_AB_RESP_APPROPRIATE, lang=lang)

    diagnosis_parts: list[str] = []
    if m["ag"] is None:
        # Na/Cl not provided — classify on HCO₃ alone
        if m["hco3"] < 22:
            diagnosis_parts.append(t(Keys.CALC_AB_DX_NON_AG, lang=lang))
        elif m["hco3"] > 26:
            diagnosis_parts.append(t(Keys.CALC_AB_DX_MET_ALK, lang=lang))
    elif m["ag"] > 12:
        diagnosis_parts.append(t(Keys.CALC_AB_DX_HIGH_AG, lang=lang))
    elif m["hco3"] < 22:
        diagnosis_parts.append(t(Keys.CALC_AB_DX_NON_AG, lang=lang))
    elif m["hco3"] > 26:
        diagnosis_parts.append(t(Keys.CALC_AB_DX_MET_ALK, lang=lang))
    if not diagnosis_parts and Keys.CALC_AB_PH_NORMAL == ph_key:
        return f"\U0001f7e2 {t(Keys.CALC_AB_DX_NORMAL, lang=lang)}"

    if m["ph"] < 7.35:
        diagnosis_parts.append(t(Keys.CALC_AB_PH_ACIDEMIA, lang=lang))
    elif m["ph"] > 7.45:
        diagnosis_parts.append(t(Keys.CALC_AB_PH_ALKALEMIA, lang=lang))
    if m["ph"] < 7.20 or m["ph"] > 7.55:
        status_emoji = "\U0001f534"
    else:
        status_emoji = "\U0001f7e0"
    return (
        f"{status_emoji} " + "; ".join(diagnosis_parts)
        + "\n" + resp_status
    )


def _interp_acid_base(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t

    assessment = _acid_base_assessment(values, lang=lang)
    return f"{assessment}\n\n{t(Keys.CALC_INTERP_ACID_BASE, lang=lang)}"


ACID_BASE_BALANCE = CalculatorDef(
    slug="acid_base_balance",
    name="Acid-Base Balance",
    description="Analyze acid-base status from blood gas values.",
    inputs=(
        CalculatorInput(
            key="ph", name="pH", unit="",
            min_value=6.0, max_value=8.0,
            error_msg="pH must be between 6.0 and 8.0.",
            name_key="calc.input.ph",
        ),
        CalculatorInput(
            key="paco2", name="PaCO2", unit="mmHg",
            min_value=5.0, max_value=120.0,
            error_msg="PaCO2 must be between 5 and 120 mmHg.",
            name_key="calc.input.paco2",
        ),
        CalculatorInput(
            key="hco3", name="HCO3", unit="mEq/L",
            min_value=1.0, max_value=80.0,
            error_msg="HCO3 must be between 1 and 80 mEq/L.",
            name_key="calc.input.hco3",
        ),
        CalculatorInput(
            key="na", name="Sodium (Na)", unit="mEq/L",
            min_value=100.0, max_value=200.0,
            error_msg="Sodium must be between 100 and 200 mEq/L.",
            name_key="calc.input.na",
            optional=True,
        ),
        CalculatorInput(
            key="cl", name="Chloride (Cl)", unit="mEq/L",
            min_value=50.0, max_value=150.0,
            error_msg="Chloride must be between 50 and 150 mEq/L.",
            name_key="calc.input.cl",
            optional=True,
        ),
    ),
    calculate=_calculate_acid_base,
    display_order=40,
    extra_validate=_validate_acid_base,
    extra_results=_acid_base_extras,
    reference="AG normal: 8–12 mEq/L; Expected PaCO2 = 1.5×HCO3+8±2",
    clinical_interpretation=_interp_acid_base,
)


# ══════════════════════════════════════════════════════════════════
# Pediatric Weight Calculator
#
# Infants/young children (age in months):
#   Weight(kg) = 0.5 × age_months + 4
# Children 1–5 years:
#   Weight(kg) = 2 × age_years + 8
# Children 5–12 years:
#   Weight(kg) = 3 × age_years + 7
# ══════════════════════════════════════════════════════════════════


def _calculate_pedi_weight(values: dict[str, Any]) -> CalculatorResult:
    age_unit = values["age_unit"]
    if age_unit == "Months":
        age_months = float(values["age_months"])
        weight = 0.5 * age_months + 4.0
        return CalculatorResult(
            value=round(weight, 1),
            unit="kg",
            label="Estimated Weight",
            formula_shown="Weight = 0.5 × age(months) + 4",
        )
    else:
        age_years = float(values["age_years"])
        if age_years <= 5:
            weight = 2.0 * age_years + 8.0
            formula = "Weight = 2 × age(years) + 8"
        else:
            weight = 3.0 * age_years + 7.0
            formula = "Weight = 3 × age(years) + 7"
        return CalculatorResult(
            value=round(weight, 1),
            unit="kg",
            label="Estimated Weight",
            formula_shown=formula,
        )


def _validate_pedi_weight(values: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    unit = values.get("age_unit", "")
    if unit == "Months":
        m = float(values.get("age_months", 0) or 0)
        if m <= 0 or m > 60:
            errors.append("Age in months must be between 1 and 60.")
    elif unit == "Years":
        y = float(values.get("age_years", 0) or 0)
        if y <= 0 or y > 12:
            errors.append("Age in years must be between 0.1 and 12.")
    return errors


def _interp_pedi_weight(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t
    age_unit = values.get("age_unit", "")
    if age_unit == "Months":
        return t(Keys.CALC_INTERP_PED_WEIGHT_MONTHS, lang=lang)
    else:
        age_years = float(values.get("age_years", 0))
        if age_years <= 5:
            return t(Keys.CALC_INTERP_PED_WEIGHT_YEARS_LOW, lang=lang)
        else:
            return t(Keys.CALC_INTERP_PED_WEIGHT_YEARS_HIGH, lang=lang)


PEDIATRIC_WEIGHT = CalculatorDef(
    slug="pediatric_weight",
    name="Pediatric Weight",
    description="Estimate pediatric weight from age.",
    inputs=(
        CalculatorInput(
            key="age_unit", name="Age Unit", unit="",
            min_value=0, max_value=0,
            error_msg="Please select age unit.",
            choices=["Months", "Years"],
            choice_keys={"Months": "calc.choice.Months", "Years": "calc.choice.Years"},
            name_key="calc.input.age_unit",
        ),
        CalculatorInput(
            key="age_months", name="Age", unit="months",
            min_value=0.0, max_value=60.0,
            error_msg="Age must be between 1 and 60 months.",
            condition={"age_unit": "Months"},
            name_key="calc.input.age_months",
        ),
        CalculatorInput(
            key="age_years", name="Age", unit="years",
            min_value=0.0, max_value=12.0,
            error_msg="Age must be between 0.1 and 12 years.",
            condition={"age_unit": "Years"},
            name_key="calc.input.age_years",
        ),
    ),
    calculate=_calculate_pedi_weight,
    display_order=60,
    extra_validate=_validate_pedi_weight,
    reference="Infant: 0.5×months+4; 1–5yr: 2×years+8; 5–12yr: 3×years+7",
    clinical_interpretation=_interp_pedi_weight,
    show_assessment=False,
    show_references=False,
)


# ══════════════════════════════════════════════════════════════════
# Maintenance Fluid Calculator (4-2-1 Rule)
#
# First 10 kg:  4 mL/kg/hr
# Second 10 kg: 2 mL/kg/hr
# Each >10 kg:  1 mL/kg/hr
# ══════════════════════════════════════════════════════════════════


def _calculate_maintenance_fluid(values: dict[str, Any]) -> CalculatorResult:
    weight = float(values["weight"])
    if weight <= 10:
        rate = weight * 4.0
    elif weight <= 20:
        rate = 10 * 4.0 + (weight - 10) * 2.0
    else:
        rate = 10 * 4.0 + 10 * 2.0 + (weight - 20) * 1.0
    return CalculatorResult(
        value=round(rate, 1),
        unit="mL/hr",
        label="Maintenance Fluid Rate",
        formula_shown="4-2-1 rule: ≤10kg→4, 10-20kg→2, >20kg→1 mL/kg/hr",
    )


def _interp_maintenance(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t
    weight = float(values["weight"])
    if weight <= 10:
        return t(Keys.CALC_INTERP_MAINTENANCE_LOW, lang=lang)
    elif weight <= 20:
        return t(Keys.CALC_INTERP_MAINTENANCE_MID, lang=lang)
    else:
        return t(Keys.CALC_INTERP_MAINTENANCE_HIGH, lang=lang)


MAINTENANCE_FLUID = CalculatorDef(
    slug="maintenance_fluid",
    name="Maintenance Fluid",
    description="Calculate pediatric maintenance fluid rate (4-2-1 rule).",
    inputs=(
        CalculatorInput(
            key="weight", name="Weight", unit="kg",
            min_value=0.5, max_value=150.0,
            error_msg="Weight must be between 0.5 and 150 kg.",
            name_key="calc.input.weight",
        ),
    ),
    calculate=_calculate_maintenance_fluid,
    display_order=70,
    reference=(
        "• Calculated by the 4-2-1 rule\n"
        "First 10 kg: 4 mL/kg/hr\nSecond 10 kg: 2 mL/kg/hr\n"
        "Remaining weight: 1 mL/kg/hr"
    ),
    clinical_interpretation=_interp_maintenance,
    show_assessment=False,
    show_references=True,
)


# ══════════════════════════════════════════════════════════════════
# Fluid Deficit Calculator
#
# Deficit = Maintenance rate × starvation hours
# Replacement: Hour 1: 50% deficit + maintenance
#              Hour 2: 25% deficit + maintenance
#              Hour 3: 25% deficit + maintenance
# ══════════════════════════════════════════════════════════════════


def _calculate_fluid_deficit(values: dict[str, Any]) -> CalculatorResult:
    weight = float(values["weight"])
    hours = float(values["hours"])

    if weight <= 10:
        maintenance_rate = weight * 4.0
    elif weight <= 20:
        maintenance_rate = 10 * 4.0 + (weight - 10) * 2.0
    else:
        maintenance_rate = 10 * 4.0 + 10 * 2.0 + (weight - 20) * 1.0

    total_deficit = maintenance_rate * hours
    h1 = total_deficit * 0.50 + maintenance_rate
    h2 = total_deficit * 0.25 + maintenance_rate
    h3 = total_deficit * 0.25 + maintenance_rate

    lines = [
        f"Total deficit: {round(total_deficit, 0)} mL",
        "",
        "Replacement schedule:",
        f"Hour 1: {round(h1, 0)} mL (50% deficit + maintenance)",
        f"Hour 2: {round(h2, 0)} mL (25% deficit + maintenance)",
        f"Hour 3: {round(h3, 0)} mL (25% deficit + maintenance)",
    ]
    return CalculatorResult(
        value="\n".join(lines),
        unit="",
        label="Fluid Deficit",
        formula_shown="Deficit = maintenance_rate × hours",
    )


def _interp_fluid_deficit(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t
    return t(Keys.CALC_INTERP_FLUID_DEFICIT, lang=lang)


def _fluid_deficit_extras(
    values: dict[str, Any], lang: str = "en",
) -> list[CalculatorResult]:
    """Fluid-deficit schedule as labeled rows (presentation only).

    Row labels are localized; the math is exactly the historical
    multi-line payload (4-2-1 maintenance, 50/25/25 replacement).
    """
    from src.i18n import Keys, t

    weight = float(values["weight"])
    hours = float(values["hours"])

    if weight <= 10:
        maintenance_rate = weight * 4.0
    elif weight <= 20:
        maintenance_rate = 10 * 4.0 + (weight - 10) * 2.0
    else:
        maintenance_rate = 10 * 4.0 + 10 * 2.0 + (weight - 20) * 1.0

    total_deficit = maintenance_rate * hours
    h1 = total_deficit * 0.50 + maintenance_rate
    h2 = total_deficit * 0.25 + maintenance_rate
    h3 = total_deficit * 0.25 + maintenance_rate

    def _hour(n: int, value: float) -> CalculatorResult:
        label = t(Keys.CALC_RESULTS_FLUID_HOUR_REPLACEMENT, lang=lang).format(n=n)
        return CalculatorResult(
            value=round(value, 0), unit="mL", label=label, formula_shown="",
        )

    return [
        CalculatorResult(
            value=round(total_deficit, 0), unit="mL",
            label=t(Keys.CALC_RESULTS_FLUID_TOTAL_DEFICIT, lang=lang),
            formula_shown="Deficit = maintenance rate × hours",
        ),
        _hour(1, h1),
        _hour(2, h2),
        _hour(3, h3),
    ]


FLUID_DEFICIT = CalculatorDef(
    slug="fluid_deficit",
    name="Fluid Deficit",
    description="Calculate fluid deficit and replacement schedule.",
    inputs=(
        CalculatorInput(
            key="weight", name="Weight", unit="kg",
            min_value=0.5, max_value=150.0,
            error_msg="Weight must be between 0.5 and 150 kg.",
            name_key="calc.input.weight",
        ),
        CalculatorInput(
            key="hours", name="Starvation Hours", unit="hours",
            min_value=0.5, max_value=168.0,
            error_msg="Hours must be between 0.5 and 168.",
            name_key="calc.input.hours",
        ),
    ),
    calculate=_calculate_fluid_deficit,
    display_order=80,
    format_result=None,
    reference=(
        "• Fluid deficit is replaced over 3 hours\n"
        "• First hour: 50% of the deficit; the rest is split over the "
        "next two hours (25% each)."
    ),
    clinical_interpretation=_interp_fluid_deficit,
    extra_results=_fluid_deficit_extras,
    results_exclusive=True,
    show_assessment=False,
)


# ══════════════════════════════════════════════════════════════════
# Blood Loss Replacement Calculator
#
# Crystalloid: 3 mL per 1 mL blood loss
# 5% Albumin: 1 mL per 1 mL blood loss
# ══════════════════════════════════════════════════════════════════


def _calculate_blood_loss(values: dict[str, Any]) -> CalculatorResult:
    blood_loss = float(values["blood_loss"])
    crystalloid = blood_loss * 3.0
    albumin = blood_loss * 1.0
    return CalculatorResult(
        value=f"Crystalloid: {round(crystalloid, 0)} mL\nAlbumin (5%): {round(albumin, 0)} mL",
        unit="",
        label="Replacement Volume",
        formula_shown="Crystalloid = 3 × blood loss; Albumin = 1 × blood loss",
    )


def _interp_blood_loss(values: dict[str, Any], lang: str = "en") -> str | None:
    from src.i18n import Keys, t
    return t(Keys.CALC_INTERP_BLOOD_LOSS, lang=lang)


def _blood_loss_extras(
    values: dict[str, Any], lang: str = "en",
) -> list[CalculatorResult]:
    """Replacement volumes as separate rows (presentation only).

    Crystalloid = 3 × blood loss; Albumin (5%) = 1 × blood loss —
    the same math as the former multi-line payload.
    """
    from src.i18n import Keys, t

    blood_loss = float(values["blood_loss"])
    crystalloid = blood_loss * 3.0
    albumin = blood_loss * 1.0
    return [
        CalculatorResult(
            value=round(crystalloid, 0), unit="mL",
            label=t(Keys.CALC_RESULTS_BL_CRYSTALLOID, lang=lang),
            formula_shown="Crystalloid = 3 × blood loss",
        ),
        CalculatorResult(
            value=round(albumin, 0), unit="mL",
            label=t(Keys.CALC_RESULTS_BL_ALBUMIN, lang=lang),
            formula_shown="",
        ),
    ]


BLOOD_LOSS_REPLACEMENT = CalculatorDef(
    slug="blood_loss_replacement",
    name="Blood Loss Replacement",
    description="Calculate fluid replacement for estimated blood loss.",
    inputs=(
        CalculatorInput(
            key="blood_loss", name="Estimated Blood Loss", unit="mL",
            min_value=1.0, max_value=10000.0,
            error_msg="Blood loss must be between 1 and 10,000 mL.",
            name_key="calc.input.blood_loss",
        ),
    ),
    calculate=_calculate_blood_loss,
    display_order=90,
    reference=(
        "• For every 3 mL of blood lost, replace with 3 mL of Crytsalloids\n"
        "• The ratio is 1:1 when Albumin 5% solution is used"
    ),
    clinical_interpretation=_interp_blood_loss,
    extra_results=_blood_loss_extras,
    results_exclusive=True,
    formula_line=False,
    show_assessment=False,
)


# ══════════════════════════════════════════════════════════════════
# All calculators (order matters for display)
# ══════════════════════════════════════════════════════════════════

ALL_CALCULATORS: tuple[CalculatorDef, ...] = (
    BMI, MAP, ETT, IBW, ACID_BASE_BALANCE,
    PEDIATRIC_WEIGHT, MAINTENANCE_FLUID, FLUID_DEFICIT, BLOOD_LOSS_REPLACEMENT,
)
