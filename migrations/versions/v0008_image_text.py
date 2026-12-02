from alembic import op
revision='0008'
down_revision='0007'

def upgrade():
    op.execute('CREATE TABLE image_text_reviews(output_id TEXT PRIMARY KEY REFERENCES panel_outputs(id),output_sha256 TEXT NOT NULL,data TEXT NOT NULL,created_at TEXT NOT NULL)')

def downgrade():raise RuntimeError('Restore a complete database backup to downgrade')
