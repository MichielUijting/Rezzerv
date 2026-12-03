"""Allow single-use household links without a preassigned email."""
from alembic import op
import sqlalchemy as sa

revision = "20261202_01"
down_revision = "20261125_01"
branch_labels = None
depends_on = None
CI_IMPACT_DOMAINS = ["auth", "shared"]


def upgrade():
    with op.batch_alter_table("household_invitations") as batch:
        batch.alter_column("invitee_email", existing_type=sa.Text(), nullable=True)


def downgrade():
    bind = op.get_bind()
    if bind.execute(sa.text("SELECT COUNT(*) FROM household_invitations WHERE invitee_email IS NULL")).scalar_one():
        raise RuntimeError("Cannot downgrade while unbound invitation records exist")
    with op.batch_alter_table("household_invitations") as batch:
        batch.alter_column("invitee_email", existing_type=sa.Text(), nullable=False)
