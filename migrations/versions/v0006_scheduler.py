from alembic import op

revision='0006'
down_revision='0005'


def upgrade():
    op.execute('CREATE TABLE production_runs(id TEXT PRIMARY KEY,project_id TEXT REFERENCES entities(id),revision INTEGER NOT NULL,data TEXT NOT NULL,updated_at TEXT NOT NULL)')
    op.execute('CREATE TABLE production_batches(id TEXT PRIMARY KEY,project_id TEXT REFERENCES entities(id),request_key TEXT NOT NULL,state TEXT NOT NULL,data TEXT NOT NULL,created_at TEXT NOT NULL,UNIQUE(project_id,request_key))')
    op.execute('''CREATE TABLE job_controls(job_id TEXT PRIMARY KEY REFERENCES jobs(id),batch_id TEXT REFERENCES production_batches(id),run_id TEXT REFERENCES production_runs(id),
        lane TEXT NOT NULL,priority INTEGER NOT NULL DEFAULT 0,attempts INTEGER NOT NULL DEFAULT 0,retries INTEGER NOT NULL DEFAULT 0,max_retries INTEGER NOT NULL DEFAULT 2,
        next_at REAL NOT NULL DEFAULT 0,waiting_since REAL,last_failure TEXT,dispatch_key TEXT UNIQUE)''')
    op.execute('''CREATE TABLE job_attempts(job_id TEXT REFERENCES jobs(id),number INTEGER NOT NULL,started_at TEXT NOT NULL,ended_at TEXT,status TEXT,error_class TEXT,error TEXT,external_id TEXT,checkpoint TEXT,input_sha256 TEXT,PRIMARY KEY(job_id,number))''')
    op.execute('CREATE TABLE job_dependencies(job_id TEXT REFERENCES jobs(id),depends_on TEXT REFERENCES jobs(id),PRIMARY KEY(job_id,depends_on),CHECK(job_id<>depends_on))')
    op.execute('CREATE INDEX job_due ON job_controls(lane,next_at,priority)')


def downgrade():raise RuntimeError('Restore a complete database backup to downgrade')
