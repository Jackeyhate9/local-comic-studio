from alembic import op

revision='0005'
down_revision='0004'


def upgrade():
    op.execute('''CREATE TABLE export_artifacts(
        id TEXT PRIMARY KEY, job_id TEXT NOT NULL REFERENCES jobs(id),
        filename TEXT NOT NULL, media_type TEXT NOT NULL, sha256 TEXT NOT NULL,
        size INTEGER NOT NULL, created_at TEXT NOT NULL, UNIQUE(job_id,filename))''')


def downgrade():
    raise RuntimeError('Restore a complete database backup to downgrade')
