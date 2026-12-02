from alembic import op
revision='0007'
down_revision='0006'
def upgrade():
    op.execute('CREATE TABLE cutout_masks(asset_id TEXT PRIMARY KEY REFERENCES assets(id),source_asset_id TEXT REFERENCES assets(id),source_sha256 TEXT NOT NULL,polygon TEXT NOT NULL,created_at TEXT NOT NULL)')
def downgrade():raise RuntimeError('Restore a complete database backup to downgrade')
