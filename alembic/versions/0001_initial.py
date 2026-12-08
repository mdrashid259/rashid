"""Initial schema; non-destructive downgrade intentionally disabled."""
from alembic import op
from earnsphere.models import Base

revision = "0001_initial"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # Creates only missing tables; does not drop or reset existing data.
    Base.metadata.create_all(bind=op.get_bind(), checkfirst=True)
    op.execute("INSERT INTO roles (name) VALUES ('user') ON CONFLICT (name) DO NOTHING")
    op.execute("INSERT INTO roles (name) VALUES ('admin') ON CONFLICT (name) DO NOTHING")
    op.execute("INSERT INTO roles (name) VALUES ('super_admin') ON CONFLICT (name) DO NOTHING")


def downgrade():
    raise RuntimeError("Destructive downgrade is disabled to protect financial/user data. Use a reviewed, additive migration instead.")
