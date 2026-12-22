"""extend calculator_configs with admin-managed metadata

Revision ID: e00000000001
Revises: d00000000001
Create Date: 2026-08-19

"""

from alembic import op
import sqlalchemy as sa

# revision identifiers
revision = "e00000000001"
down_revision = "d00000000001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Rename slug -> calculator_slug and add new columns
    with op.batch_alter_table("calculator_configs") as batch:
        batch.alter_column(
            "slug",
            new_column_name="calculator_slug",
        )
        batch.add_column(sa.Column("name", sa.String(100), nullable=False, server_default=""))
        batch.add_column(sa.Column("description", sa.String(500), nullable=False, server_default=""))
        batch.add_column(sa.Column("inputs_json", sa.Text(), nullable=False, server_default="[]"))
        batch.add_column(sa.Column("result_label", sa.String(100), nullable=False, server_default="Result"))
        batch.add_column(sa.Column("result_unit", sa.String(50), nullable=False, server_default=""))

    # Seed default names for the 5 initial calculators
    op.execute(
        "UPDATE calculator_configs SET name='Body Mass Index (BMI)', description='Calculate BMI from weight and height.', "
        "inputs_json='[{\"key\":\"weight\",\"name\":\"Weight\",\"unit\":\"kg\"},{\"key\":\"height\",\"name\":\"Height\",\"unit\":\"cm\"}]', "
        "result_label='BMI', result_unit='kg/m²' WHERE calculator_slug='bmi'"
    )
    op.execute(
        "UPDATE calculator_configs SET name='Mean Arterial Pressure (MAP)', description='Calculate MAP from systolic and diastolic blood pressure.', "
        "inputs_json='[{\"key\":\"sbp\",\"name\":\"Systolic Blood Pressure\",\"unit\":\"mmHg\"},{\"key\":\"dbp\",\"name\":\"Diastolic Blood Pressure\",\"unit\":\"mmHg\"}]', "
        "result_label='MAP', result_unit='mmHg' WHERE calculator_slug='map'"
    )
    op.execute(
        "UPDATE calculator_configs SET name='ETT Length', description='Estimate oral ETT insertion depth from patient height.', "
        "inputs_json='[{\"key\":\"height\",\"name\":\"Height\",\"unit\":\"cm\"}]', "
        "result_label='ETT Insertion Depth', result_unit='cm' WHERE calculator_slug='ett_length'"
    )
    op.execute(
        "UPDATE calculator_configs SET name='Anion Gap', description='Calculate anion gap from serum sodium, chloride, and bicarbonate.', "
        "inputs_json='[{\"key\":\"na\",\"name\":\"Sodium (Na)\",\"unit\":\"mEq/L\"},{\"key\":\"cl\",\"name\":\"Chloride (Cl)\",\"unit\":\"mEq/L\"},{\"key\":\"hco3\",\"name\":\"Bicarbonate (HCO₃)\",\"unit\":\"mEq/L\"}]', "
        "result_label='Anion Gap', result_unit='mEq/L' WHERE calculator_slug='anion_gap'"
    )
    op.execute(
        "UPDATE calculator_configs SET name='Ideal Body Weight (IBW)', description='Calculate ideal body weight using the Devine formula.', "
        "inputs_json='[{\"key\":\"sex\",\"name\":\"Sex\",\"unit\":\"\",\"choices\":[\"Male\",\"Female\"]},{\"key\":\"height\",\"name\":\"Height\",\"unit\":\"cm\"}]', "
        "result_label='Ideal Body Weight', result_unit='kg' WHERE calculator_slug='ibw'"
    )

    # Drop old index and recreate with new column name
    op.drop_index("idx_calc_config_slug", table_name="calculator_configs")
    op.create_index("idx_calc_config_slug", "calculator_configs", ["calculator_slug"], unique=True)


def downgrade() -> None:
    with op.batch_alter_table("calculator_configs") as batch:
        batch.drop_index("idx_calc_config_slug")
        batch.alter_column(
            "calculator_slug",
            new_column_name="slug",
        )
        batch.drop_column("name")
        batch.drop_column("description")
        batch.drop_column("inputs_json")
        batch.drop_column("result_label")
        batch.drop_column("result_unit")
    op.create_index("idx_calc_config_slug", "calculator_configs", ["slug"], unique=True)
