"""Separate, source-version-bound financial receipt disposition evidence."""
from alembic import op
import sqlalchemy as sa

revision = "20261217_01"
down_revision = "20261216_02"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["receipt", "shared"]


def upgrade():
    op.create_table(
        "receipt_financial_dispositions",
        sa.Column("household_id", sa.Text(), sa.ForeignKey("household_registry.id", ondelete="CASCADE"), nullable=False),
        sa.Column("receipt_table_id", sa.Text(), sa.ForeignKey("receipt_tables.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_version", sa.String(64), nullable=False),
        sa.Column("handled_by", sa.Text(), nullable=False),
        sa.Column("handled_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("household_id", "receipt_table_id", "source_version", name="pk_receipt_financial_dispositions"),
        sa.CheckConstraint("household_id <> '0'", name="ck_financial_disposition_household"),
        sa.CheckConstraint("length(source_version)=64", name="ck_financial_disposition_proof"),
        sa.CheckConstraint("length(trim(handled_by))>0", name="ck_financial_disposition_actor"),
    )
    op.create_index("ix_financial_disposition_receipt", "receipt_financial_dispositions", ["receipt_table_id"])
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        schema = bind.execute(sa.text("SELECT current_schema()")).scalar_one()
        q = bind.dialect.identifier_preparer.quote_identifier
        bind.exec_driver_sql(
            "CREATE TRIGGER inhuis_maintenance_write_gate BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {q(schema)}.{q('receipt_financial_dispositions')} FOR EACH STATEMENT "
            f"EXECUTE FUNCTION {q(schema)}.inhuis_maintenance_write_barrier()"
        )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM receipt_financial_dispositions")).scalar_one():
        raise RuntimeError("Financieel afhandelingsbewijs aanwezig; downgrade veilig gestopt.")
    op.drop_table("receipt_financial_dispositions")
