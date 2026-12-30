"""Local application notifications. Only the service owner chooses a receiver."""
from contextlib import closing
from dataclasses import dataclass, field
import hashlib
import hmac
import http.client
import json
import re
import secrets
import sqlite3
import threading
import time
import uuid


PATH = '/aawf/events'
STATUSES = {'completed', 'paused', 'blocked', 'partial', 'failed', 'cancelled', 'interrupted'}


@dataclass(frozen=True)
class Target:
    port: int
    attempts: int
    key: bytes = field(repr=False)

    @property
    def identity(self):
        return hashlib.sha256(str(self.port).encode() + b':' + self.key).hexdigest()


def _validate(data, service_port):
    if (not isinstance(data, dict) or set(data) != {'version', 'enabled', 'port', 'max_attempts'}
            or type(data['version']) is not int or data['version'] != 1
            or type(data['enabled']) is not bool or type(data['port']) is not int
            or not 1 <= data['port'] <= 65535 or data['port'] == service_port
            or type(data['max_attempts']) is not int or not 1 <= data['max_attempts'] <= 6):
        raise ValueError('Invalid callbacks.json. Choose a distinct receiver port and 1-6 attempts.')


def load_target(root, service_port, token):
    from .service import _unique
    if not root.path('callbacks.json').exists():
        return None
    data = json.loads(root.read('callbacks.json').lstrip('\ufeff'), object_pairs_hook=_unique)
    _validate(data, service_port)
    if not data['enabled']:
        return None
    key = root.read('callback.key').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{43}', key) or key == token:
        raise ValueError('Expected a separate private callback.key')
    return Target(data['port'], data['max_attempts'], key.encode())


def manage(args):
    from .service import load, _private_file
    from .request_journal import RequestJournal
    root, token, port, mode, _ = load(args.service_dir)
    if args.init:
        data = dict(version=1, enabled=True, port=8770 if args.port is None else args.port, max_attempts=4)
        _validate(data, port)
        config = root.path('callbacks.json')
        key = root.path('callback.key')
        if config.exists() or key.exists():
            raise ValueError('Callback settings already exist')
        _private_file(key, secrets.token_urlsafe(32) + '\n')
        _private_file(config, json.dumps(data, indent=2) + '\n')
        print('Created callbacks.json and private callback.key. Restart the service to enable delivery.')
        return 0
    if args.port is not None:
        raise ValueError('Use --port with --init')
    target = load_target(root, port, token)
    counts = dict(waiting=0, pending=0, delivered=0, exhausted=0, other_destination=0)
    directory = root.path('runs/caller_' + hashlib.sha256(mode.encode()).hexdigest())
    if target and directory.is_dir():
        with closing(RequestJournal(directory).connect()) as db:
            if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='callbacks'").fetchone():
                for dest, state, count in db.execute('SELECT dest,state,count(*) FROM callbacks GROUP BY dest,state'):
                    counts[state if dest == target.identity else 'other_destination'] += count
    print(json.dumps(dict(enabled=bool(target), port=target.port if target else None, **counts)))
    return 0


def _signature(key, stamp, body):
    return hmac.digest(key, stamp.encode('ascii') + b'.' + body, 'sha256').hex()


def verify_callback(key, body, headers):
    """Verify the original bytes before parsing. Receiver must also deduplicate event_id."""
    stamp = headers.get('X-AAWF-Timestamp', '')
    signature = headers.get('X-AAWF-Signature', '')
    if (not key or len(body) > 8192 or not re.fullmatch('[0-9]{1,12}', stamp)
            or abs(time.time() - int(stamp)) > 300 or not re.fullmatch('[0-9a-f]{64}', signature)
            or not hmac.compare_digest(_signature(key, stamp, body), signature)):
        raise ValueError('Invalid or expired callback signature')
    event = json.loads(body)
    if (not isinstance(event, dict) or event.get('version') != 1
            or not re.fullmatch('[0-9a-f]{32}', str(event.get('event_id')))
            or event.get('status') not in STATUSES or event.get('event_type') != 'run.' + event['status']):
        raise ValueError('Invalid callback envelope')
    return event


def _send(target, body):
    stamp = str(int(time.time()))
    headers = {'Content-Type': 'application/json', 'X-AAWF-Timestamp': stamp,
               'X-AAWF-Signature': _signature(target.key, stamp, body)}
    try:
        with closing(http.client.HTTPConnection('127.0.0.1', target.port, timeout=2)) as conn:
            conn.request('POST', PATH, body, headers)
            with conn.getresponse() as response:
                return 200 <= response.status < 300
    except (OSError, http.client.HTTPException):
        return False


def _outcome(db, anchor, boundary):
    """Select the first settlement in this launch, even if another resume already ran."""
    previous = '0' * 64
    current = budget = False
    for body, prev, digest in db.execute('SELECT body,previous_hash,hash FROM events ORDER BY seq'):
        if prev != previous or hashlib.sha256((prev + body).encode()).hexdigest() != digest:
            raise ValueError('Invalid trace')
        previous = digest
        current |= prev == anchor
        if current:
            event = json.loads(body)
            if event['event_type'] == 'BUDGET_EXHAUSTED':
                payload = event['payload']
                budget |= (payload.get('reason') == 'wall time' or
                           payload.get('record', {}).get('role') == 'lead')
            if event['event_type'] == 'TASK_COMPLETED':
                result = event['payload']['record']
                status = result['status']
                if status not in STATUSES:
                    raise ValueError('Unknown status')
                usage = {k: v for k, v in result['cost'].items()
                         if k in ('total_tokens', 'external_cost', 'uncertain_calls') and type(v) in (int, float)}
                return dict(status=status, verified=result['verified'] is True, usage=usage,
                            budget_pause=status == 'paused' and budget, result_event_id=event['event_id'])
        if digest == boundary:
            break
    raise ValueError('No settled result')


class Outbox:
    def __init__(self, dashboard, target):
        self.dashboard = dashboard
        self.target = target
        self.stop = threading.Event()
        self.thread = threading.Thread(target=self._work, name='application-callbacks', daemon=True)
        with closing(dashboard.journal.connect()) as db:
            db.execute("""CREATE TABLE IF NOT EXISTS callbacks (
                id TEXT PRIMARY KEY, dest TEXT, run TEXT, anchor TEXT, boundary TEXT,
                state TEXT DEFAULT 'waiting', body TEXT, attempts INTEGER DEFAULT 0, due REAL DEFAULT 0)""")
            db.execute('CREATE INDEX IF NOT EXISTS callback_due ON callbacks(dest,state,due)')
        self.thread.start()

    def register(self, db, run_id, checkpoint):
        # Same transaction as request deduplication. A resume bounds any earlier undelivered launch.
        anchor = checkpoint[0] if checkpoint else '0' * 64
        db.execute("UPDATE callbacks SET boundary=? WHERE run=? AND state='waiting' AND boundary IS NULL",
                   (anchor, run_id))
        db.execute('INSERT INTO callbacks(id,dest,run,anchor) VALUES(?,?,?,?)',
                   (uuid.uuid4().hex, self.target.identity, run_id, anchor))

    def _stage(self, db):
        from .gui import ACTIVE
        rows = db.execute("SELECT id,run,anchor,boundary FROM callbacks WHERE dest=? AND state='waiting'",
                          (self.target.identity,)).fetchall()
        for event_id, run_id, anchor, boundary in rows:
            with self.dashboard.lock:
                run = self.dashboard.runs.get(run_id)
                if run and run.state in ACTIVE and not boundary:
                    continue
                state = run.state if run else 'interrupted'
                # A crash between receipt and execution leaves a retryable reservation.
                # Its original submission can still start, with this same event ID.
                if (run and state == 'interrupted' and not run.task_id
                        and not run.directory.exists()):
                    continue
            try:
                if not run:
                    raise ValueError('Missing run')
                with closing(self.dashboard._database(run.directory)) as trace:
                    outcome = _outcome(trace, anchor, boundary)
                if state == 'failed' and not boundary and outcome['status'] != 'failed':
                    raise ValueError('Host failed after recording the result')
            except (ValueError, OSError, KeyError, TypeError, AttributeError, sqlite3.DatabaseError):
                outcome = dict(status='failed' if state == 'failed' else 'interrupted', verified=False,
                               budget_pause=False, usage=None, result_event_id=None)
            body = json.dumps(dict(version=1, event_id=event_id, run_id=run_id,
                                   event_type='run.' + outcome['status'], **outcome))
            with db:
                db.execute("UPDATE callbacks SET state='pending', body=? WHERE id=?", (body, event_id))

    def _deliver(self, db):
        row = db.execute("""SELECT id,body,attempts FROM callbacks WHERE dest=? AND state='pending'
                            AND due<=? ORDER BY due,rowid LIMIT 1""", (self.target.identity, time.time())).fetchone()
        if not row:
            return False
        event_id, body, attempts = row
        # Reserve before sending. A lost acknowledgement must never reset the attempt cap.
        if attempts >= self.target.attempts:
            with db:
                db.execute("UPDATE callbacks SET state='exhausted' WHERE id=?", (event_id,))
            return True
        last = attempts + 1 >= self.target.attempts
        with db:
            db.execute('UPDATE callbacks SET attempts=?,state=?,due=? WHERE id=?',
                       (attempts + 1, 'exhausted' if last else 'pending', time.time() + 2**attempts, event_id))
        if _send(self.target, body.encode()):
            with db:
                db.execute("UPDATE callbacks SET state='delivered' WHERE id=?", (event_id,))
        return True

    def _work(self):
        while True:
            try:
                with closing(self.dashboard.journal.connect()) as db:
                    while True:
                        self._stage(db)
                        if self.stop.is_set():
                            return
                        if not self._deliver(db):
                            self.stop.wait(.25)
            except sqlite3.Error:
                if self.stop.is_set():
                    return
            self.stop.wait(.25)

    def close(self):
        self.stop.set()
        self.thread.join(timeout=5)
