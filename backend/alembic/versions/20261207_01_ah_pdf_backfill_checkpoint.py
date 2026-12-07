"""Add bounded original-PDF repair progress to existing AH account scopes."""
from alembic import op
import sqlalchemy as sa

revision = "20261207_01"
down_revision = "20261205_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["receipt", "auth", "shared"]

_TABLES = ("retailer_account_credentials", "personal_retailer_account_credentials")


def upgrade():
    for table in _TABLES:
        op.add_column(table, sa.Column("pdf_backfill_state_json", sa.Text(), nullable=False,
                                      server_default=sa.text("'{}'")))


def downgrade():
    for table in _TABLES:
        if op.get_bind().execute(sa.text(
            f"SELECT COUNT(*) FROM {table} WHERE pdf_backfill_state_json <> '{{}}'"
        )).scalar_one():
            raise RuntimeError("AH PDF-herstelvoortgang aanwezig: verliesvrije downgrade geweigerd")
    for table in reversed(_TABLES):
        op.drop_column(table, "pdf_backfill_state_json")
