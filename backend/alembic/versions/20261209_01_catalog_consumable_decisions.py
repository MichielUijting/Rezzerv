"""Explicit Catalogus consumable decisions, independent of GPC/CBS and household settings."""
from alembic import op
import sqlalchemy as sa

revision = "20261209_01"
down_revision = "20261208_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["catalog", "auth", "shared"]


def upgrade():
    # One append-only authority: the highest version is the current decision.
    # No row means unknown; no name-derived backfill.
    op.create_table(
        "global_product_consumable_decisions",
        sa.Column("global_product_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("consumable", sa.Boolean(), nullable=False),
        sa.Column("confirmed_by", sa.Text(), nullable=False),
        sa.Column("evidence", sa.Text(), nullable=False),
        sa.Column("confirmed_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("global_product_id", "version", name="pk_catalog_consumable_decision"),
        sa.CheckConstraint("version > 0", name="ck_catalog_consumable_version"),
        sa.CheckConstraint("length(trim(confirmed_by)) > 0", name="ck_catalog_consumable_actor"),
        sa.CheckConstraint("length(trim(evidence)) > 0", name="ck_catalog_consumable_evidence"),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        schema = bind.execute(sa.text("SELECT current_schema()")).scalar_one()
        quote = bind.dialect.identifier_preparer.quote_identifier
        bind.exec_driver_sql(
            "CREATE TRIGGER inhuis_maintenance_write_gate "
            "BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {quote(schema)}.{quote('global_product_consumable_decisions')} FOR EACH STATEMENT "
            f"EXECUTE FUNCTION {quote(schema)}.inhuis_maintenance_write_barrier()"
        )


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM global_product_consumable_decisions LIMIT 1"
    )).first():
        raise RuntimeError("Bevestigde verbruiksclassificaties aanwezig; downgrade veilig gestopt.")
    op.drop_table("global_product_consumable_decisions")
