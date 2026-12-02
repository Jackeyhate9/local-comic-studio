from alembic import op

revision = '0003'
down_revision = '0002'


def upgrade():
    for definition in ["kind TEXT NOT NULL DEFAULT 'probe'", 'external_id TEXT', "checkpoint TEXT NOT NULL DEFAULT '{}'", 'progress TEXT']:
        op.execute('ALTER TABLE jobs ADD COLUMN ' + definition)
    op.execute('''CREATE TABLE production_links(
        entity_id TEXT PRIMARY KEY REFERENCES entities(id),
        parent_id TEXT REFERENCES entities(id), source_id TEXT REFERENCES entities(id),
        source_revision INTEGER, ordinal INTEGER NOT NULL DEFAULT 0)''')
    op.execute('''CREATE TABLE candidate_links(
        analysis_id TEXT REFERENCES entities(id), candidate_key TEXT,
        character_id TEXT REFERENCES entities(id), decision TEXT NOT NULL,
        PRIMARY KEY(analysis_id,candidate_key))''')
    op.execute('''CREATE TABLE panel_outputs(
        id TEXT PRIMARY KEY, panel_id TEXT REFERENCES entities(id), panel_revision INTEGER NOT NULL,
        job_id TEXT UNIQUE REFERENCES jobs(id), asset_id TEXT REFERENCES assets(id),
        adopted INTEGER NOT NULL DEFAULT 0, metadata TEXT NOT NULL, created_at TEXT NOT NULL)''')


def downgrade():
    raise RuntimeError('Restore a full database backup to downgrade')
