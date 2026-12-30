"""Durable launch receipts and a process-lifetime SQLite execution lease."""
from contextlib import closing
import hashlib
import sqlite3

from .store import canonical
from .tools import FileWorkspace


class RequestConflict(ValueError):
    pass


class RequestJournal:
    def __init__(self, root):
        self.workspace = FileWorkspace(root)

    def connect(self):
        path = self.workspace.path('dashboard-requests.sqlite')
        for suffix in ('-journal', '-wal', '-shm'):
            self.workspace.path(path.name + suffix)
        db = sqlite3.connect(path, timeout=5)
        db.execute('CREATE TABLE IF NOT EXISTS requests (key TEXT PRIMARY KEY, fingerprint TEXT NOT NULL, run TEXT NOT NULL)')
        db.execute('CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, directory TEXT, objective TEXT, kind TEXT, created TEXT, task TEXT)')
        return db

    def lease(self):
        path = self.workspace.path('dashboard-execution.sqlite')
        for suffix in ('-journal', '-wal', '-shm'):
            self.workspace.path(path.name + suffix)
        db = sqlite3.connect(path, timeout=0, check_same_thread=False)
        try:
            db.execute('BEGIN IMMEDIATE')
        except sqlite3.OperationalError as exc:
            db.close()
            raise RequestConflict('Another dashboard execution owns this runs directory') from exc
        return db

    @staticmethod
    def fingerprint(operation, target, data):
        return hashlib.sha256(canonical([operation, target, data]).encode()).hexdigest()

    def lookup(self, key, fingerprint):
        with closing(self.connect()) as db:
            row = db.execute('SELECT fingerprint,run FROM requests WHERE key=?', (key,)).fetchone()
        if row and row[0] != fingerprint:
            raise RequestConflict('Request identifier already belongs to a different operation or payload')
        return row[1] if row else None

    def record(self, key, fingerprint, run, *, callbacks=None, anchor=None):
        with closing(self.connect()) as db, db:
            db.execute('INSERT OR IGNORE INTO runs VALUES(?,?,?,?,?,?)',
                       (run.id, run.directory.name, run.objective, run.kind, run.created, run.task_id))
            try:
                db.execute('INSERT INTO requests VALUES(?,?,?)', (key, fingerprint, run.id))
            except sqlite3.IntegrityError as exc:
                raise RequestConflict('Request was accepted concurrently; retry with the same identifier') from exc

            if callbacks:
                callbacks.register(db, run.id, anchor)

    def bind(self, run_id, task_id):
        with closing(self.connect()) as db, db:
            db.execute('UPDATE runs SET task=? WHERE id=?', (task_id, run_id))

    def runs(self):
        if not self.workspace.path('dashboard-requests.sqlite').exists():
            return []
        with closing(self.connect()) as db:
            return db.execute('SELECT * FROM runs').fetchall()
