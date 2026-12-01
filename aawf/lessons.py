"""Local operator-curated incident and discovery notes for explicit reuse."""
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

from .project_inputs import reference_documents
from .store import canonical
from .tools import FileWorkspace


def field(value, limit):
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > limit:
        raise ValueError(f'Provide nonempty text within {limit} UTF-8 bytes.')
    return value.strip()


def execute(args):
    ws = FileWorkspace(args.library)
    path = ws.path('lessons.sqlite')
    for suffix in ('-journal', '-shm', '-wal'):
        ws.path(path.name + suffix)
    with closing(sqlite3.connect(path)) as db, db:
        db.row_factory = sqlite3.Row
        db.execute('CREATE TABLE IF NOT EXISTS lessons (id TEXT PRIMARY KEY, kind TEXT, title TEXT, observation TEXT, evidence TEXT, advice TEXT, review TEXT)')
        if args.operation == 'add':
            values = [args.kind, field(args.title, 200), field(args.observation, 2000),
                      field(args.evidence, 2000), field(args.advice, 2000)]
            reference_documents({'lesson.md':'\n'.join(values)})
            key = hashlib.sha256(canonical(values).encode()).hexdigest()
            db.execute('INSERT OR IGNORE INTO lessons VALUES (?, ?, ?, ?, ?, ?, NULL)', (key, *values))
            return {'id':key}
        if args.operation == 'search':
            query = args.query.strip().casefold()
            rows = db.execute('SELECT * FROM lessons ORDER BY title,id')
            hits = []
            for row in rows:
                if query in ' '.join(row[k] for k in ('kind','title','observation','advice')).casefold():
                    hits.append({k:row[k] for k in ('id','kind','title')} | {'reviewed':bool(row['review'])})
                    if len(hits) == 20:
                        break
            return hits
        row = db.execute('SELECT * FROM lessons WHERE id=?', (args.id,)).fetchone()
        if not row:
            raise ValueError('Unknown note in this library.')
        if args.operation == 'show':
            return dict(row)
        if args.operation == 'review':
            finding = field(args.finding, 2000)
            reference_documents({'finding.md':finding})
            updated = db.execute('UPDATE lessons SET review=? WHERE id=? AND review IS NULL', (finding,args.id))
            if not updated.rowcount:
                raise ValueError('This note already has a recorded review.')
            return {'id':args.id,'reviewed':True}
        if not row['review']:
            raise ValueError('Record the operator evidence review before exporting.')
        note = f"# {row['title']}\n\n" + '\n\n'.join(f"**{label}**\n\n{row[k]}" for k,label in (
            ('kind','Type'),('observation','Observation'),('evidence','Evidence'),('advice','Advice'),('review','Operator review')))
        note += f"\n\nLocal note {row['id']}. Recheck applicability to the current task.\n"
        reference_documents({args.output.name:note})
        with args.output.open('x',encoding='utf-8') as out:
            out.write(note)
        return {'exported':str(args.output)}


def add_parser(commands):
    parser = commands.add_parser('lessons', help='Manage a private incident and discovery library')
    parser.add_argument('--library', type=Path, required=True)
    modes = parser.add_subparsers(dest='operation', required=True)
    add = modes.add_parser('add')
    add.add_argument('kind', choices=('incident','discovery'))
    for name in ('title','observation','evidence','advice'):
        add.add_argument('--'+name,required=True)
    modes.add_parser('search').add_argument('query',nargs='?',default='')
    for name in ('show','review','export'):
        action = modes.add_parser(name)
        action.add_argument('id')
        if name == 'review':
            action.add_argument('--finding',required=True,help='What you checked and where the advice applies')
        if name == 'export':
            action.add_argument('--output',required=True,type=Path)
