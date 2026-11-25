"""Compare worker handoffs, observed communication and cost in saved programming runs."""
import argparse
import json
from contextlib import closing
from pathlib import Path

from aawf.programming_scorecard import programming_scorecard, detail_markdown
from aawf.report import markdown_html
from aawf.store import Store


def scorecard(directory):
    with closing(Store.readonly(directory / 'trace.sqlite')) as store:
        store.db.execute('BEGIN')
        if not store.verify_integrity():
            raise ValueError('Trace integrity check failed')
        events = store.events()
        task_ids = {e['task_id'] for e in events}
        if len(task_ids) != 1 or events[-1]['event_type'] not in ('CHECKPOINT_SAVED', 'TASK_COMPLETED'):
            raise ValueError('Expected one settled task in the saved trace')
        task_id = task_ids.pop()
        agents = store.records(task_id, 'agent')
        results = store.records(task_id, 'result')
        data = dict(events=events, agents=agents, results=results, artifacts=store.records(task_id, 'artifact'), integrity=True)
    card = programming_scorecard(data, directory / 'files', directory.name)
    if card is None:
        raise ValueError('Expected a saved Python programming result')
    return card


def markdown(cards):
    lines = ['# Saved programming runs', '',
             '| Run | Outcome | Independent verification | Final host check | Peer messages delivered / sent | Seconds | Accounted cost |',
             '| --- | --- | --- | --- | --- | ---: | ---: |']
    for c in cards:
        lines.append(f"| {c['run']} | {c['status']} | {c['verified']} | {c['host_check'] or 'unconfirmed'} | "
                     f"{c['peer_delivered']} / {c['peer_sent']} | {c['elapsed_seconds']:.1f} | ${c['cost']['external_cost']:.4f} |")
    for c in cards:
        lines.extend(['', '## ' + c['run'], ''])
        lines.append(detail_markdown(c))
    return '\n'.join(lines) + '\n'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directories', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, help='Save Markdown, HTML and JSON in a new directory')
    args = parser.parse_args()
    cards = [scorecard(directory) for directory in args.directories]
    report = markdown(cards)
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
        (args.output / 'scorecard.md').write_text(report, encoding='utf-8')
        (args.output / 'scorecard.json').write_text(json.dumps(cards, indent=2), encoding='utf-8')
        (args.output / 'scorecard.html').write_text('<!doctype html><meta charset="utf-8"><title>Programming scorecard</title>'
            '<style>body{font:16px system-ui;max-width:1050px;margin:2em auto;padding:1em}th,td{padding:.4em;text-align:left}'
            'table{border-collapse:collapse}td,th{border-bottom:1px solid #ccc}</style>' + markdown_html(report), encoding='utf-8')
        print(args.output / 'scorecard.html')
    else:
        print(report)
