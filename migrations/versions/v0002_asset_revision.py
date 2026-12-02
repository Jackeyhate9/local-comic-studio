from alembic import op

revision = '0002'
down_revision = '0001'


def upgrade():
    op.execute('ALTER TABLE assets ADD COLUMN entity_revision INTEGER NOT NULL DEFAULT 1')


def downgrade():
    raise RuntimeError('Restore a database backup to downgrade')
