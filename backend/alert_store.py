"""告警事件和邮件队列的 SQLite 存储。"""

from contextlib import closing, contextmanager
import json
from pathlib import Path
import sqlite3


SCHEMA = """
CREATE TABLE IF NOT EXISTS alert_events (
    id INTEGER PRIMARY KEY,
    metric TEXT NOT NULL,
    resource TEXT NOT NULL,
    triggered_at TEXT NOT NULL,
    trigger_value REAL NOT NULL,
    threshold REAL NOT NULL,
    duration_seconds INTEGER NOT NULL,
    trigger_snapshot TEXT NOT NULL,
    history TEXT NOT NULL,
    recovered_at TEXT,
    recovered_value REAL
);
CREATE UNIQUE INDEX IF NOT EXISTS active_alert_resource
    ON alert_events(metric, resource) WHERE recovered_at IS NULL;
CREATE TABLE IF NOT EXISTS alert_mail (
    id INTEGER PRIMARY KEY,
    event_id INTEGER NOT NULL REFERENCES alert_events(id),
    kind TEXT NOT NULL CHECK (kind IN ('trigger', 'recovery')),
    status TEXT NOT NULL DEFAULT 'pending',
    ai_status TEXT NOT NULL DEFAULT 'pending',
    ai_text TEXT NOT NULL DEFAULT '',
    reason TEXT NOT NULL DEFAULT '',
    mail_snapshot TEXT,
    UNIQUE(event_id, kind)
);
CREATE INDEX IF NOT EXISTS mail_status ON alert_mail(status, id);
"""


class AlertStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.connect() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(SCHEMA)

    @contextmanager
    def connect(self):
        with closing(sqlite3.connect(self.path, timeout=5)) as db, db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA foreign_keys=ON")
            yield db

    def resume(self, mail_configured):
        with self.connect() as db:
            db.execute("UPDATE alert_mail SET status='pending' WHERE status='preparing'")
            db.execute("""
                UPDATE alert_mail SET status='uncertain', reason='上次发送中断，请核对收件箱'
                WHERE status='sending'
            """)
            if mail_configured:
                db.execute("""
                    UPDATE alert_mail SET status='pending', reason=''
                    WHERE status='unconfigured' AND kind='trigger'
                      AND event_id IN (SELECT id FROM alert_events WHERE recovered_at IS NULL)
                """)

    def active_keys(self):
        with self.connect() as db:
            return {
                (row["metric"], row["resource"]) for row in db.execute(
                    "SELECT metric, resource FROM alert_events WHERE recovered_at IS NULL"
                )
            }

    def trigger(self, key, time, value, rule, snapshot, history):
        with self.connect() as db:
            cursor = db.execute("""
                INSERT INTO alert_events (
                    metric, resource, triggered_at, trigger_value, threshold, duration_seconds,
                    trigger_snapshot, history
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(metric, resource) WHERE recovered_at IS NULL DO NOTHING
            """, (*key, time, value, rule.high, rule.high_for,
                  json.dumps(snapshot, ensure_ascii=False), json.dumps(history, ensure_ascii=False)))
            if cursor.rowcount:
                db.execute("INSERT INTO alert_mail(event_id, kind) VALUES (?, 'trigger')", (cursor.lastrowid,))

    def recover(self, key, time, value, send_recovery):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            event = db.execute("""
                SELECT id FROM alert_events WHERE metric=? AND resource=? AND recovered_at IS NULL
            """, key).fetchone()
            if event is not None:
                db.execute(
                    "UPDATE alert_events SET recovered_at=?, recovered_value=? WHERE id=?",
                    (time, value, event["id"]),
                )
                if send_recovery:
                    db.execute("INSERT INTO alert_mail(event_id, kind) VALUES (?, 'recovery')", (event["id"],))

    def claim_next(self):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("""
                SELECT m.id AS mail_id, m.event_id, m.kind, e.* FROM alert_mail m
                JOIN alert_events e ON e.id=m.event_id
                WHERE m.status='pending' ORDER BY m.id LIMIT 1
            """).fetchone()
            if row is None:
                return None
            db.execute("UPDATE alert_mail SET status='preparing' WHERE id=?", (row["mail_id"],))
            return dict(row)

    def prepared(self, job, ai_status, ai_text, snapshot, mail_ready):
        with self.connect() as db:
            db.execute("""
                UPDATE alert_mail SET status=?, ai_status=?, ai_text=?, mail_snapshot=?, reason=''
                WHERE id=? AND status='preparing'
            """, ("sending" if mail_ready else "unconfigured", ai_status, ai_text,
                  json.dumps(snapshot, ensure_ascii=False), job["mail_id"]))

    def finish(self, mail_id, state, reason=""):
        with self.connect() as db:
            db.execute("UPDATE alert_mail SET status=?, reason=? WHERE id=?", (state, reason, mail_id))

    def record_processing_error(self, mail_id):
        with self.connect() as db:
            db.execute("""
                UPDATE alert_mail SET status = CASE WHEN status='sending' THEN 'uncertain' ELSE 'failed' END,
                       reason='后台处理出现异常，请查看服务日志'
                WHERE id=? AND status IN ('preparing', 'sending')
            """, (mail_id,))

    def history(self):
        with self.connect() as db:
            events = [dict(row) for row in db.execute("""
                SELECT e.id, e.metric, e.resource, e.triggered_at, e.trigger_value, e.threshold,
                       e.duration_seconds, e.recovered_at, e.recovered_value, e.trigger_snapshot,
                       e.history, m.ai_status, m.ai_text, m.status AS mail_status, m.reason AS mail_reason,
                       m.mail_snapshot, recovery.status AS recovery_mail_status
                FROM alert_events e JOIN alert_mail m ON e.id=m.event_id AND m.kind='trigger'
                LEFT JOIN alert_mail recovery ON e.id=recovery.event_id AND recovery.kind='recovery'
                ORDER BY e.id DESC LIMIT 50
            """)]
        for event in events:
            for key in ("trigger_snapshot", "history", "mail_snapshot"):
                event[key] = json.loads(event[key]) if event[key] else None
        return events
