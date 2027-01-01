"""Add optional, explicitly confirmed sales-package composition to Catalogus."""
from alembic import op
import sqlalchemy as sa

revision = "20261231_01"
down_revision = "20261217_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["shared", "receipt"]


def upgrade():
    # No backfill: historical size is a total, not composition evidence.
    op.add_column("global_products", sa.Column("sale_package_json", sa.Text(), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM global_products WHERE sale_package_json IS NOT NULL"
    )).scalar_one():
        raise RuntimeError("Bevestigd verpakkingsbewijs aanwezig; downgrade veilig gestopt.")
    op.drop_column("global_products", "sale_package_json")
