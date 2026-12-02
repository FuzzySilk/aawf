"""Append-only SQLite event log and versioned workspace records.

Hash chaining detects changes; it is not protection against a hostile database owner.
"""
import hashlib
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


def canonical(value: Any) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False)


def identifier(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex[:12]}"


class Store:
    @classmethod
    def readonly(cls, path):
        """Read an existing trace without creating files, tables or WAL settings."""
        reader = cls.__new__(cls)
        reader.path = Path(path).absolute()
        reader.db = sqlite3.connect(reader.path.as_uri() + '?mode=ro', uri=True, timeout=1)
        return reader

    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.path)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL, body TEXT NOT NULL,
                previous_hash TEXT NOT NULL, hash TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS records (
                seq INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL, kind TEXT NOT NULL, id TEXT NOT NULL, body TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS record_lookup ON records(task_id, kind, id);
            CREATE INDEX IF NOT EXISTS events_task_seq ON events(task_id, seq);
            CREATE INDEX IF NOT EXISTS records_task_seq ON records(task_id, seq);
            CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events
                BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events
                BEGIN SELECT RAISE(ABORT, 'events are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS records_no_update BEFORE UPDATE ON records
                BEGIN SELECT RAISE(ABORT, 'records are append-only'); END;
            CREATE TRIGGER IF NOT EXISTS records_no_delete BEFORE DELETE ON records
                BEGIN SELECT RAISE(ABORT, 'records are append-only'); END;
        """)

    def _event(self, task_id, event_type, payload, agent_id=None, **cost):
        previous = self.db.execute("SELECT hash FROM events ORDER BY seq DESC LIMIT 1").fetchone()
        previous = previous[0] if previous else "0" * 64
        event = dict(event_id=identifier("event"), timestamp=datetime.now(timezone.utc).isoformat(),
                     task_id=task_id, agent_id=agent_id, event_type=event_type,
                     payload=payload, token_cost=cost.get("token_cost", 0),
                     tool_cost=cost.get("tool_cost", 0), parent_event=cost.get("parent_event"))
        body = canonical(event)
        digest = hashlib.sha256((previous + body).encode()).hexdigest()
        self.db.execute("INSERT INTO events(task_id,body,previous_hash,hash) VALUES(?,?,?,?)",
                        (task_id, body, previous, digest))
        return event

    def event(self, task_id, event_type, payload, agent_id=None, **cost):
        with self.db:
            return self._event(task_id, event_type, payload, agent_id, **cost)

    def put(self, task_id, kind, record, event_type, agent_id=None):
        return self.put_many(task_id, kind, [record], event_type, agent_id)[0]

    def put_many(self, task_id, kind, records, event_type, agent_id=None):
        """Commit a group of record versions and their audit events together."""
        saved = []
        with self.db:
            for record in records:
                saved.append(self._put_record(task_id, kind, record, event_type, agent_id))
        return saved

    def _put_record(self, task_id, kind, record, event_type, agent_id=None):
        # Caller owns the transaction so related effects can commit together.
        body = canonical(record)
        self.db.execute("INSERT INTO records(task_id,kind,id,body) VALUES(?,?,?,?)",
                        (task_id, kind, record["id"], body))
        self._event(task_id, event_type, {"kind": kind, "record": record}, agent_id)
        return json.loads(body)

    def records(self, task_id, kind=None):
        sql = "SELECT kind,id,body FROM records WHERE task_id=?"
        args = [task_id]
        if kind:
            sql += " AND kind=?"
            args.append(kind)
        latest = {}
        for kind_, id_, body in self.db.execute(sql + " ORDER BY seq", args):
            latest[(kind_, id_)] = json.loads(body)
        return list(latest.values())

    def get(self, task_id, kind, id_):
        row = self.db.execute("SELECT body FROM records WHERE task_id=? AND kind=? AND id=? ORDER BY seq DESC LIMIT 1",
                              (task_id, kind, id_)).fetchone()
        if not row:
            raise ValueError(f"Unknown {kind}: {id_}")
        return json.loads(row[0])

    def events(self, task_id=None):
        rows = self.db.execute("SELECT body FROM events" + (" WHERE task_id=?" if task_id else "") + " ORDER BY seq",
                               (task_id,) if task_id else ())
        return [json.loads(row[0]) for row in rows]

    def verify_integrity(self):
        previous = "0" * 64
        for body, prev, digest in self.db.execute("SELECT body,previous_hash,hash FROM events ORDER BY seq"):
            if prev != previous or hashlib.sha256((previous + body).encode()).hexdigest() != digest:
                return False
            previous = digest
        return True

    def close(self):
        self.db.close()
