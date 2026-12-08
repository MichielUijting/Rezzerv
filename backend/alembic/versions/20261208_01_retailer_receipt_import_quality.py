"""Persist original digital-import observations with the canonical receipt."""
from alembic import op
import sqlalchemy as sa

revision = "20261208_01"
down_revision = "20261207_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["receipt", "shared"]


def upgrade():
    op.add_column("receipt_tables", sa.Column("retailer_import_quality_json", sa.Text(), nullable=True))


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM receipt_tables WHERE retailer_import_quality_json IS NOT NULL"
    )).scalar_one():
        raise RuntimeError("Importkwaliteitsbewijs aanwezig: verliesvrije downgrade geweigerd")
    op.drop_column("receipt_tables", "retailer_import_quality_json")
