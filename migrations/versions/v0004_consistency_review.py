from alembic import op

revision='0004'
down_revision='0003'


def upgrade():
    op.execute('CREATE TABLE reference_profiles(asset_id TEXT PRIMARY KEY REFERENCES assets(id),revision INTEGER NOT NULL,data TEXT NOT NULL,updated_at TEXT NOT NULL)')
    op.execute('CREATE TABLE review_policies(project_id TEXT PRIMARY KEY REFERENCES entities(id),revision INTEGER NOT NULL,data TEXT NOT NULL,updated_at TEXT NOT NULL)')
    op.execute('CREATE TABLE review_reports(id TEXT PRIMARY KEY,output_id TEXT REFERENCES panel_outputs(id),job_id TEXT UNIQUE REFERENCES jobs(id),status TEXT NOT NULL,data TEXT NOT NULL,fingerprint TEXT NOT NULL,created_at TEXT NOT NULL)')
    op.execute('CREATE TABLE review_decisions(id TEXT PRIMARY KEY,report_id TEXT REFERENCES review_reports(id),decision TEXT NOT NULL,note TEXT NOT NULL,created_at TEXT NOT NULL)')
    op.execute('CREATE TABLE repair_attempts(job_id TEXT PRIMARY KEY REFERENCES jobs(id),report_id TEXT UNIQUE REFERENCES review_reports(id),root_output_id TEXT REFERENCES panel_outputs(id),panel_id TEXT REFERENCES entities(id),page_id TEXT NOT NULL,created_at TEXT NOT NULL)')


def downgrade():
    raise RuntimeError('Restore a full database backup to downgrade')
