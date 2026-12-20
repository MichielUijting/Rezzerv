"""Receipt-local promotion-name evidence; independent of product identity."""
from alembic import op
import sqlalchemy as sa

revision = "20261216_02"
down_revision = "20261216_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["receipt", "shared"]


def upgrade():
    op.create_table(
        "receipt_discount_alias_evidence",
        sa.Column("household_id", sa.Text(), sa.ForeignKey("household_registry.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("offer_label", sa.String(240), nullable=False),
        sa.Column("source_receipt_id", sa.Text(), sa.ForeignKey("receipt_tables.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source_digest", sa.String(64), nullable=False),
        sa.Column("external_receipt_id", sa.Text(), nullable=False),
        sa.Column("article_code", sa.String(80), nullable=False),
        sa.Column("article_label", sa.String(240), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("household_id","provider","kind","offer_label","source_receipt_id",
                                name="pk_receipt_discount_alias_evidence"),
        sa.CheckConstraint("household_id <> '0'", name="ck_discount_evidence_regular_household"),
        sa.CheckConstraint("provider = 'ah' AND kind IN ('BBOX','BONUS')", name="ck_discount_evidence_source"),
        sa.CheckConstraint("length(source_digest)=64 AND length(trim(external_receipt_id))>0",
                           name="ck_discount_evidence_provenance"),
        sa.CheckConstraint("length(trim(offer_label))>0 AND length(trim(article_code))>0 AND length(trim(article_label))>0",
                           name="ck_discount_evidence_identity"),
    )
    op.create_index("ix_discount_evidence_receipt", "receipt_discount_alias_evidence", ["source_receipt_id"])
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        schema = bind.execute(sa.text("SELECT current_schema()")).scalar_one()
        q = bind.dialect.identifier_preparer.quote_identifier
        bind.exec_driver_sql(
            "CREATE TRIGGER inhuis_maintenance_write_gate BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {q(schema)}.{q('receipt_discount_alias_evidence')} FOR EACH STATEMENT "
            f"EXECUTE FUNCTION {q(schema)}.inhuis_maintenance_write_barrier()"
        )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT COUNT(*) FROM receipt_discount_alias_evidence")).scalar_one():
        raise RuntimeError("Kortingsnaamregister bevat bronbewijs; downgrade veilig gestopt.")
    op.drop_table("receipt_discount_alias_evidence")
