"""Append-only register of exact receipt exclusion decisions."""
from alembic import op
import sqlalchemy as sa

revision = "20261216_01"
down_revision = "20261209_02"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["receipt", "catalog", "auth", "inventory", "shared"]

_SEEDS = ("brabantiazgl", "disney zegel", "glazenzegel", "mini")


def upgrade():
    table = op.create_table(
        "receipt_exclusion_rule_versions",
        sa.Column("rule_id", sa.String(80), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("label", sa.String(240), nullable=False),
        sa.Column("article_code", sa.String(80), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("valid_from", sa.Date()),
        sa.Column("valid_until", sa.Date()),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("changed_by", sa.Text(), nullable=False),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.text("CURRENT_TIMESTAMP")),
        sa.PrimaryKeyConstraint("rule_id", "version", name="pk_receipt_exclusion_rule_version"),
        sa.CheckConstraint("version > 0", name="ck_receipt_exclusion_version"),
        sa.CheckConstraint("provider IN ('ah','jumbo','lidl','picnic')", name="ck_receipt_exclusion_provider"),
        sa.CheckConstraint("amount = 0", name="ck_receipt_exclusion_zero_amount"),
        sa.CheckConstraint("length(trim(label)) > 0 AND length(trim(article_code)) > 0",
                           name="ck_receipt_exclusion_identity"),
        sa.CheckConstraint("length(trim(reason)) > 0 AND length(trim(changed_by)) > 0",
                           name="ck_receipt_exclusion_audit"),
        sa.CheckConstraint("valid_from IS NULL OR valid_until IS NULL OR valid_from <= valid_until",
                           name="ck_receipt_exclusion_dates"),
    )
    op.bulk_insert(table, [
        dict(rule_id="seed-ah-" + label.replace(" ", "-"), version=1,
             provider="ah", label=label, article_code="0", amount=0,
             reason="Bestaande goedgekeurde gratis promotieregel",
             valid_from=None, valid_until=None, active=True,
             changed_by="migration:20261216_01") for label in _SEEDS
    ])
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        schema = bind.execute(sa.text("SELECT current_schema()")).scalar_one()
        quote = bind.dialect.identifier_preparer.quote_identifier
        bind.exec_driver_sql(
            "CREATE TRIGGER inhuis_maintenance_write_gate "
            "BEFORE INSERT OR UPDATE OR DELETE OR TRUNCATE "
            f"ON {quote(schema)}.{quote('receipt_exclusion_rule_versions')} FOR EACH STATEMENT "
            f"EXECUTE FUNCTION {quote(schema)}.inhuis_maintenance_write_barrier()"
        )


def downgrade():
    rows = op.get_bind().execute(sa.text(
        "SELECT rule_id, version, changed_by FROM receipt_exclusion_rule_versions"
    )).mappings().all()
    expected = {"seed-ah-" + label.replace(" ", "-") for label in _SEEDS}
    if (len(rows) != len(expected) or {row["rule_id"] for row in rows} != expected
            or any(row["version"] != 1 or row["changed_by"] != "migration:20261216_01" for row in rows)):
        raise RuntimeError("Uitsluitingsregister bevat beheerhistorie; downgrade veilig gestopt.")
    op.drop_table("receipt_exclusion_rule_versions")
