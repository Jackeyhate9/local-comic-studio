from alembic import op
revision = "0001"
down_revision = None

def upgrade():
    sql = '\n            CREATE TABLE IF NOT EXISTS migrations(version INTEGER PRIMARY KEY);\n            CREATE TABLE IF NOT EXISTS entities(\n              id TEXT PRIMARY KEY, project_id TEXT REFERENCES entities(id), kind TEXT NOT NULL,\n              data TEXT NOT NULL, revision INTEGER NOT NULL, locked INTEGER NOT NULL DEFAULT 0,\n              created_at TEXT NOT NULL, updated_at TEXT NOT NULL);\n            CREATE INDEX IF NOT EXISTS entity_project ON entities(project_id,kind);\n            CREATE TABLE IF NOT EXISTS revisions(\n              entity_id TEXT REFERENCES entities(id), revision INTEGER, data TEXT NOT NULL,\n              created_at TEXT NOT NULL, PRIMARY KEY(entity_id,revision));\n            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);\n            CREATE TABLE IF NOT EXISTS assets(\n              id TEXT PRIMARY KEY, entity_id TEXT REFERENCES entities(id), purpose TEXT NOT NULL,\n              filename TEXT NOT NULL, sha256 TEXT NOT NULL, width INTEGER, height INTEGER, created_at TEXT NOT NULL);\n            CREATE TABLE IF NOT EXISTS approvals(\n              project_id TEXT REFERENCES entities(id), stage TEXT, entity_id TEXT REFERENCES entities(id),\n              revision INTEGER NOT NULL, decision TEXT NOT NULL, created_at TEXT NOT NULL,\n              PRIMARY KEY(project_id,stage));\n            CREATE TABLE IF NOT EXISTS jobs(\n              id TEXT PRIMARY KEY, project_id TEXT REFERENCES entities(id), status TEXT NOT NULL,\n              input TEXT NOT NULL, result TEXT, error TEXT, created_at TEXT NOT NULL, updated_at TEXT NOT NULL);\n            CREATE TABLE IF NOT EXISTS events(\n              seq INTEGER PRIMARY KEY AUTOINCREMENT, job_id TEXT REFERENCES jobs(id), status TEXT NOT NULL, created_at TEXT NOT NULL);\n            INSERT OR IGNORE INTO migrations VALUES(1);\n            '
    for statement in sql.split(";"):
        if statement.strip():
            op.execute(statement)

def downgrade():
    raise RuntimeError("Use a database backup to restore an older version")
