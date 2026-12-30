"""Run a local inbox with python -m examples.callback_receiver from the repository."""
import argparse
from contextlib import closing
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import sqlite3

from aawf.callbacks import PATH, verify_callback


def accept(inbox, key, body, headers):
    event = verify_callback(key, body, headers)
    with closing(sqlite3.connect(inbox)) as db, db:
        db.execute('CREATE TABLE IF NOT EXISTS inbox (id TEXT PRIMARY KEY, body TEXT NOT NULL)')
        inserted = db.execute('INSERT OR IGNORE INTO inbox VALUES(?,?)',
                              (event['event_id'], json.dumps(event))).rowcount
    return event if inserted else None


class Receiver(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        self.connection.settimeout(3)
        if self.path != PATH:
            return self.send_error(404)
        try:
            length = int(self.headers.get('Content-Length', '0'))
            if not 0 < length <= 8192:
                return self.send_error(413)
            event = accept(self.server.inbox, self.server.key, self.rfile.read(length), self.headers)
        except (TypeError, ValueError):
            return self.send_error(403)
        except sqlite3.Error:
            return self.send_error(503)
        if event:
            print(event['run_id'], event['event_type'], event['event_id'], flush=True)
        self.send_response(204)
        self.end_headers()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--key', type=Path, default=Path('data/service/callback.key'))
    parser.add_argument('--inbox', type=Path, default=Path('data/callback-inbox.sqlite'))
    parser.add_argument('--port', type=int, default=8770)
    args = parser.parse_args()
    with ThreadingHTTPServer(('127.0.0.1', args.port), Receiver) as server:
        server.key = args.key.read_bytes().strip()
        server.inbox = args.inbox
        print(f'Listening on 127.0.0.1:{args.port}{PATH}', flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == '__main__':
    main()
