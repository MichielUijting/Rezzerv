"""Relate a barcode-free sale unit to its individually barcoded component."""
from alembic import op
import sqlalchemy as sa

revision = "20261231_02"
down_revision = "20261231_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["shared", "receipt"]


def upgrade():
    # Alembic emits normal ALTER statements on PostgreSQL. Only the isolated
    # SQLite legacy-contract tests need batch recreation to add a constraint.
    with op.batch_alter_table("global_products") as batch:
        batch.add_column(sa.Column("sale_package_component_id", sa.Text(), nullable=True))
        batch.create_foreign_key("fk_global_products_sale_package_component", "global_products",
                                 ["sale_package_component_id"], ["id"])
        batch.create_index("ix_global_products_sale_package_component", ["sale_package_component_id"])


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM global_products WHERE sale_package_component_id IS NOT NULL"
    )).scalar_one():
        raise RuntimeError("Bevestigde verpakkingsrelaties aanwezig; downgrade veilig gestopt.")
    with op.batch_alter_table("global_products") as batch:
        batch.drop_index("ix_global_products_sale_package_component")
        batch.drop_constraint("fk_global_products_sale_package_component", type_="foreignkey")
        batch.drop_column("sale_package_component_id")
