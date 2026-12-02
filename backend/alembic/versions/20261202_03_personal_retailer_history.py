"""Preserve personal browser history separately from existing household history."""
from alembic import op
import sqlalchemy as sa

revision = "20261202_03"
down_revision = "20261202_02"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["receipt", "auth", "shared"]


def upgrade():
    op.create_table("personal_retailer_history_runs",
        sa.Column("household_id",sa.Text(),nullable=False),
        sa.Column("user_id",sa.Text(),nullable=False),
        sa.Column("provider",sa.Text(),nullable=False),
        sa.Column("run_id",sa.Text(),nullable=False),
        sa.Column("from_date",sa.Date(),nullable=False),
        sa.Column("to_date",sa.Date(),nullable=False),
        sa.Column("scan_complete",sa.Boolean(),nullable=False,server_default=sa.false()),
        sa.Column("queue_ids",sa.Text(),nullable=False,server_default="[]"),
        sa.PrimaryKeyConstraint("household_id","user_id","provider"))
    op.create_table("personal_retailer_history_queue",
        sa.Column("household_id",sa.Text(),nullable=False),
        sa.Column("user_id",sa.Text(),nullable=False),
        sa.Column("provider",sa.Text(),nullable=False),
        sa.Column("run_id",sa.Text(),nullable=False),
        sa.Column("queue_id",sa.Text(),nullable=False),
        sa.PrimaryKeyConstraint("household_id","user_id","provider","run_id","queue_id"))
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        schema = bind.execute(sa.text("SELECT current_schema()")).scalar_one()
        q = bind.dialect.identifier_preparer.quote_identifier
        for table in ("personal_retailer_history_runs", "personal_retailer_history_queue",):
            bind.exec_driver_sql(
                "CREATE TRIGGER inhuis_maintenance_write_gate "
                "BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
                f"ON {q(schema)}.{q(table)} FOR EACH STATEMENT "
                f"EXECUTE FUNCTION {q(schema)}.inhuis_maintenance_write_barrier()"
            )


def downgrade():
    for table in ("personal_retailer_history_queue","personal_retailer_history_runs"):
        if op.get_bind().execute(sa.text(f"SELECT COUNT(*) FROM {table}")).scalar_one():
            raise RuntimeError("Cannot downgrade while personal retailer history exists")
    op.drop_table("personal_retailer_history_queue")
    op.drop_table("personal_retailer_history_runs")
