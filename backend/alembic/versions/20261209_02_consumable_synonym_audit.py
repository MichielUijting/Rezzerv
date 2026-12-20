"""Extend the existing synonym audit authority to consumable decisions."""
from alembic import op
import sqlalchemy as sa

revision = "20261209_02"
down_revision = "20261209_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["catalog", "auth", "shared"]


def _constraint(values):
    with op.batch_alter_table("article_classification_sync_events") as batch:
        batch.drop_constraint("ck_article_sync_system", type_="check")
        batch.create_check_constraint("ck_article_sync_system", values)


def upgrade():
    _constraint("classification_system IN ('GPC','CBS','CON')")


def downgrade():
    if op.get_bind().execute(sa.text(
        "SELECT 1 FROM article_classification_sync_events WHERE classification_system='CON' LIMIT 1"
    )).first():
        raise RuntimeError("Verbruikssynchronisatie bevat historie; downgrade veilig gestopt.")
    _constraint("classification_system IN ('GPC','CBS')")
