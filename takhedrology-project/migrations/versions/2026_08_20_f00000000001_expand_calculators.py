"""expand calculators to 9: add acid-base, pediatric, fluid, blood loss

Revision ID: f00000000001
Revises: e00000000001
Create Date: 2026-08-20

"""

from alembic import op

revision = "f00000000001"
down_revision = "e00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Remove old anion_gap
    op.execute("DELETE FROM calculator_configs WHERE calculator_slug = 'anion_gap'")

    # Rename ett_length -> ett and update metadata
    op.execute(
        "UPDATE calculator_configs SET calculator_slug = 'ett', "
        "name = 'ETT Size & Depth', "
        "description = 'Estimate endotracheal tube size and insertion depth.', "
        "inputs_json = '[{\"key\":\"age_group\",\"name\":\"Patient Group\",\"unit\":\"\",\"choices\":[\"Infant (<1 year)\",\"Child (>1 year)\"]},{\"key\":\"weight_kg\",\"name\":\"Weight\",\"unit\":\"kg\"},{\"key\":\"age_years\",\"name\":\"Age\",\"unit\":\"years\"}]', "
        "result_label = 'ETT Size & Depth', result_unit = '' "
        "WHERE calculator_slug = 'ett_length'"
    )

    # Update IBW to use metric formula
    op.execute(
        "UPDATE calculator_configs SET "
        "description = 'Calculate ideal body weight using the Devine formula.', "
        "inputs_json = '[{\"key\":\"sex\",\"name\":\"Sex\",\"unit\":\"\",\"choices\":[\"Male\",\"Female\"]},{\"key\":\"height\",\"name\":\"Height\",\"unit\":\"cm\"}]', "
        "result_label = 'Ideal Body Weight', result_unit = 'kg' "
        "WHERE calculator_slug = 'ibw'"
    )

    # Add acid_base_balance
    op.execute(
        "INSERT INTO calculator_configs (calculator_slug, name, description, inputs_json, "
        "result_label, result_unit, enabled, display_order) VALUES "
        "('acid_base_balance', 'Acid-Base Balance', "
        "'Analyze acid-base status from blood gas values.', "
        "'[{\"key\":\"ph\",\"name\":\"pH\",\"unit\":\"\"},{\"key\":\"paco2\",\"name\":\"PaCO2\",\"unit\":\"mmHg\"},"
        "{\"key\":\"hco3\",\"name\":\"HCO3\",\"unit\":\"mEq/L\"},{\"key\":\"na\",\"name\":\"Sodium (Na)\",\"unit\":\"mEq/L\"},"
        "{\"key\":\"cl\",\"name\":\"Chloride (Cl)\",\"unit\":\"mEq/L\"}]', "
        "'Acid-Base Balance', '', 1, 40)"
    )

    # Add pediatric_weight
    op.execute(
        "INSERT INTO calculator_configs (calculator_slug, name, description, inputs_json, "
        "result_label, result_unit, enabled, display_order) VALUES "
        "('pediatric_weight', 'Pediatric Weight', "
        "'Estimate pediatric weight from age.', "
        "'[{\"key\":\"age_unit\",\"name\":\"Age Unit\",\"unit\":\"\",\"choices\":[\"Months\",\"Years\"]},"
        "{\"key\":\"age_months\",\"name\":\"Age\",\"unit\":\"months\"},{\"key\":\"age_years\",\"name\":\"Age\",\"unit\":\"years\"}]', "
        "'Estimated Weight', 'kg', 1, 60)"
    )

    # Add maintenance_fluid
    op.execute(
        "INSERT INTO calculator_configs (calculator_slug, name, description, inputs_json, "
        "result_label, result_unit, enabled, display_order) VALUES "
        "('maintenance_fluid', 'Maintenance Fluid', "
        "'Calculate pediatric maintenance fluid rate (4-2-1 rule).', "
        "'[{\"key\":\"weight\",\"name\":\"Weight\",\"unit\":\"kg\"}]', "
        "'Maintenance Fluid Rate', 'mL/hr', 1, 70)"
    )

    # Add fluid_deficit
    op.execute(
        "INSERT INTO calculator_configs (calculator_slug, name, description, inputs_json, "
        "result_label, result_unit, enabled, display_order) VALUES "
        "('fluid_deficit', 'Fluid Deficit', "
        "'Calculate fluid deficit and replacement schedule.', "
        "'[{\"key\":\"weight\",\"name\":\"Weight\",\"unit\":\"kg\"},{\"key\":\"hours\",\"name\":\"Starvation Hours\",\"unit\":\"hours\"}]', "
        "'Fluid Deficit', '', 1, 80)"
    )

    # Add blood_loss_replacement
    op.execute(
        "INSERT INTO calculator_configs (calculator_slug, name, description, inputs_json, "
        "result_label, result_unit, enabled, display_order) VALUES "
        "('blood_loss_replacement', 'Blood Loss Replacement', "
        "'Calculate fluid replacement for estimated blood loss.', "
        "'[{\"key\":\"blood_loss\",\"name\":\"Estimated Blood Loss\",\"unit\":\"mL\"}]', "
        "'Replacement Volume', '', 1, 90)"
    )


def downgrade() -> None:
    op.execute("DELETE FROM calculator_configs WHERE calculator_slug IN "
               "('acid_base_balance','pediatric_weight','maintenance_fluid',"
               "'fluid_deficit','blood_loss_replacement')")
    op.execute("UPDATE calculator_configs SET calculator_slug = 'anion_gap', "
               "name = 'Anion Gap' WHERE calculator_slug = 'acid_base_balance'")
    op.execute("UPDATE calculator_configs SET calculator_slug = 'ett_length', "
               "name = 'ETT Length' WHERE calculator_slug = 'ett'")
