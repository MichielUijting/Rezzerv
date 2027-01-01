"""Relate a barcode-free sale unit to its individually barcoded component."""
from alembic import op
import sqlalchemy as sa

revision = "20261231_02"
down_revision = "20261231_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["shared", "receipt"]


def upgrade():
    # SQLite is used only by the isolated legacy-schema/data-equivalence tests.
    # An inline nullable REFERENCES column is additive there; batch recreation
    # would rewrite the frozen Catalogus table and its historical constraints.
    if op.get_bind().dialect.name == "sqlite":
        op.execute(sa.text(
            "ALTER TABLE global_products ADD COLUMN sale_package_component_id TEXT "
            "CONSTRAINT fk_global_products_sale_package_component REFERENCES global_products(id)"
        ))
    else:
        op.add_column("global_products", sa.Column("sale_package_component_id", sa.Text(), nullable=True))
        op.create_foreign_key("fk_global_products_sale_package_component", "global_products", "global_products",
                              ["sale_package_component_id"], ["id"])
    op.create_index("ix_global_products_sale_package_component", "global_products", ["sale_package_component_id"])


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM global_products WHERE sale_package_component_id IS NOT NULL"
    )).scalar_one():
        raise RuntimeError("Bevestigde verpakkingsrelaties aanwezig; downgrade veilig gestopt.")
    op.drop_index("ix_global_products_sale_package_component", table_name="global_products")
    if op.get_bind().dialect.name != "sqlite":
        op.drop_constraint("fk_global_products_sale_package_component", "global_products", type_="foreignkey")
    # SQLite removes the inline constraint with its nullable column (no table
    # recreation). PostgreSQL drops the separately declared FK above.
    op.drop_column("global_products", "sale_package_component_id")
