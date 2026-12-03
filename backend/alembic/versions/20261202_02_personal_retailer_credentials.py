"""Personal retailer credentials without reassigning existing household accounts."""
from alembic import op
import sqlalchemy as sa

revision = "20261202_02"
down_revision = "20261202_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["receipt", "auth", "shared"]


def upgrade():
    op.create_table(
        "personal_retailer_account_credentials",
        sa.Column("household_id", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("user_id", sa.Text(), nullable=False),
        sa.Column("credential_ciphertext", sa.Text(), nullable=False),
        sa.Column("known_receipt_ids_json", sa.Text(), nullable=False, server_default="[]"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_sync_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("household_id", "provider", "user_id", name="pk_personal_retailer_credentials"),
    )
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        schema = bind.execute(sa.text("SELECT current_schema()")).scalar_one()
        q = bind.dialect.identifier_preparer.quote_identifier
        for table in ("personal_retailer_account_credentials",):
            bind.exec_driver_sql(
                "CREATE TRIGGER inhuis_maintenance_write_gate "
                "BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
                f"ON {q(schema)}.{q(table)} FOR EACH STATEMENT "
                f"EXECUTE FUNCTION {q(schema)}.inhuis_maintenance_write_barrier()"
            )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM personal_retailer_account_credentials")).scalar_one():
        raise RuntimeError("Cannot downgrade while personal retailer credentials exist")
    op.drop_table("personal_retailer_account_credentials")
