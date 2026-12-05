"""Durable AH import summary without receipt content or OAuth secrets."""
from alembic import op
import sqlalchemy as sa

revision = "20261205_01"
down_revision = "20261202_03"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["receipt", "auth", "shared"]


def upgrade():
    op.create_table(
        "retailer_ah_import_outcomes",
        sa.Column("household_id", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("receipts_new", sa.Integer(), nullable=True),
        sa.Column("receipts_processed", sa.Integer(), nullable=True),
        sa.Column("receipts_failed", sa.Integer(), nullable=True),
        sa.Column("reasons_json", sa.Text(), nullable=False, server_default="[]"),
        sa.PrimaryKeyConstraint("household_id", "user_id"),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        schema = bind.execute(sa.text("SELECT current_schema()")).scalar_one()
        q = bind.dialect.identifier_preparer.quote_identifier
        bind.exec_driver_sql(
            "CREATE TRIGGER inhuis_maintenance_write_gate "
            "BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {q(schema)}.{q('retailer_ah_import_outcomes')} FOR EACH STATEMENT "
            f"EXECUTE FUNCTION {q(schema)}.inhuis_maintenance_write_barrier()"
        )


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT COUNT(*) FROM retailer_ah_import_outcomes"
    )).scalar_one():
        raise RuntimeError("AH-importresultaten aanwezig: downgrade zonder gegevensverlies geweigerd")
    op.drop_table("retailer_ah_import_outcomes")
