import json
import sqlite3
import uuid
from sqlalchemy import create_engine
from alembic.config import Config
from alembic import command
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path


def now():
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, root):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / 'studio.sqlite3'
        self.engine = create_engine('sqlite:///' + self.path.as_posix(), connect_args={'check_same_thread': False, 'timeout': 15})
        config = Config()
        config.set_main_option('script_location', str(Path(__file__).resolve().parents[2] / 'migrations'))
        with self.engine.begin() as connection:
            config.attributes['connection'] = connection
            command.upgrade(config, 'head')
        with self.db() as db:
            db.execute("UPDATE job_attempts SET ended_at=?,status='interrupted' WHERE ended_at IS NULL",(now(),))
            db.execute("UPDATE jobs SET status='interrupted',error='进程结束；可显式重试' WHERE status='running'")
            db.execute("UPDATE jobs SET status='queued' WHERE kind='image' AND external_id IS NOT NULL AND status='interrupted'")
            db.execute("UPDATE jobs SET status='reconcile_required',error='提交回执不确定，先核对 ComfyUI 原任务' WHERE kind='image' AND external_id IS NULL AND status='interrupted' AND json_extract(checkpoint,'$.stage')='submitting'")

    @contextmanager
    def db(self):
        proxy = self.engine.raw_connection()
        db = proxy.driver_connection
        try:
            db.row_factory = sqlite3.Row
            db.execute('PRAGMA foreign_keys=ON')
            db.execute('PRAGMA journal_mode=WAL')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            proxy.close()

    @staticmethod
    def entity(row):
        if row is None:
            return None
        result = dict(row)
        result['data'] = json.loads(result['data'])
        result['locked'] = bool(result['locked'])
        return result

    def get(self, entity_id):
        with self.db() as db:
            return self.entity(db.execute('SELECT * FROM entities WHERE id=?', (entity_id,)).fetchone())

    def list(self, kind, project_id=None):
        with self.db() as db:
            rows = db.execute('SELECT * FROM entities WHERE kind=? AND project_id IS ? ORDER BY created_at', (kind, project_id)).fetchall()
            return [self.entity(r) for r in rows]

    def write(self, kind, project_id, data, entity_id=None, expected=0):
        with self.db() as db:
            db.execute('BEGIN IMMEDIATE')
            old = self.entity(db.execute('SELECT * FROM entities WHERE id=?', (entity_id,)).fetchone()) if entity_id else None
            if entity_id and old is None:
                raise LookupError('档案不存在')
            if old and (old['locked'] or old['revision'] != expected):
                raise ValueError('档案已锁定或版本冲突，请重新载入')
            if not old and expected != 0:
                raise ValueError('新档案版本必须为 0')
            if kind == 'outfit':
                owner = db.execute('SELECT locked FROM entities WHERE id=?', (data['character_id'],)).fetchone()
                if owner and owner['locked']:
                    raise ValueError('人物资产已锁定')
            ident = entity_id or str(uuid.uuid4())
            rev = old['revision'] + 1 if old else 1
            encoded = json.dumps(data, ensure_ascii=False)
            stamp = now()
            if old:
                db.execute('UPDATE entities SET data=?,revision=?,updated_at=? WHERE id=?', (encoded, rev, stamp, ident))
            else:
                db.execute('INSERT INTO entities VALUES(?,?,?,?,?,0,?,?)', (ident, project_id, kind, encoded, rev, stamp, stamp))
            db.execute('INSERT INTO revisions VALUES(?,?,?,?)', (ident, rev, encoded, stamp))
        return self.get(ident)
