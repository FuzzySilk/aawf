"""Compare worker handoffs, observed communication and cost in saved programming runs."""
import argparse
import hashlib
import json
from contextlib import closing
from pathlib import Path

from aawf.collaboration_report import observations
from aawf.identity import agent_names
from aawf.report import markdown_html
from aawf.sandbox import source_snapshot
from aawf.store import Store


def version_readers(events, handoffs):
    """Match successful full-file reads after an observed write or handoff of those bytes."""
    versions, pending, readers = {}, {}, {}
    for event in events:
        kind, actor, payload = event['event_type'], event['agent_id'], event['payload']
        if kind == 'FILE_HANDOFF_RECORDED':
            h = payload['record']
            for path, digest in h['files'].items():
                if digest:
                    versions.setdefault((path, digest), set()).add(h['from'])
        elif kind == 'TOOL_CALLED':
            pending[actor] = payload['arguments'].get('path') if payload['tool'] == 'read_file' else None
        elif kind == 'TOOL_FAILED':
            pending.pop(actor, None)
        elif kind == 'TOOL_COMPLETED':
            path = pending.pop(actor, None)
            result = payload['result']
            if payload['tool'] in ('edit_file', 'write_file') and isinstance(result, dict) and result.get('changed'):
                version = (result['path'], result['sha256'])
                if handoffs.get(actor, {}).get('files', {}).get(version[0]) == version[1]:
                    versions.setdefault(version, set()).add(actor)
            elif payload['tool'] == 'read_file' and path and isinstance(result, str):
                version = (path, hashlib.sha256(result.encode('utf-8')).hexdigest())
                for worker in versions.get(version, set()) - {actor}:
                    readers.setdefault((worker, *version), set()).add(actor)
    return readers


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
        if not results or not any(e['event_type'] == 'TASK_STARTED' and
                                  e['payload'].get('context', {}).get('python_sandbox') for e in events):
            raise ValueError('Expected a saved Python programming result')
        handoffs = {h['from']: h for h in store.records(task_id, 'file_handoff')}
        host = store.records(task_id, 'host_acceptance')
        artifacts = store.records(task_id, 'artifact')
    result = results[-1]
    final = result.get('answer_or_artifact')
    programs = [a for a in final.get('artifacts', []) if a['type'] == 'program'
                and isinstance(a.get('content'), dict)] if result['status'] == 'completed' and isinstance(final, dict) else []
    final_digest = programs[0]['content'].get('source_snapshot_sha256') if len(programs) == 1 else None
    hashes = None
    if final_digest and (directory / 'files').is_dir():
        _, manifest, digest = source_snapshot(directory / 'files')
        if digest == final_digest:
            hashes = {f['path']: f['sha256'] for f in manifest}
    accepted = next((r['status'] for r in reversed(host) if final_digest and r['source_snapshot_sha256'] == final_digest), None)
    peer = observations(dict(events=events, agents=agents, results=results, artifacts=artifacts))
    names = agent_names(agents)
    exact_reads = version_readers(events, handoffs)
    costs = {a['id']: dict(name=names[a['id']], role=a['role'], calls=0, tokens=0, model_usd=0., tool_usd=0.) for a in agents}
    coordination_actions = {}
    messages, receipts, reads = {}, {}, {}
    for event in events:
        kind, actor, payload = event['event_type'], event['agent_id'], event['payload']
        if kind == 'MESSAGE_SENT':
            message = payload['record']
            messages[message['id']] = message
        elif kind == 'MESSAGES_DELIVERED':
            for ref in payload['ids']:
                message = messages.get(ref)
                if message and message['to'] == actor:
                    for artifact in message.get('artifact_refs', []):
                        receipts.setdefault((message['from'], artifact), set()).add(actor)
        elif kind in ('ARTIFACTS_READ', 'PEER_EVIDENCE_READ'):
            for ref in payload['artifact_ids']:
                reads.setdefault(ref, set()).add(actor)
        if actor not in costs:
            continue
        account = costs[actor]
        if kind == 'MODEL_REQUESTED':
            account['calls'] += 1
        elif kind in ('MODEL_COMPLETED', 'MODEL_FAILED'):
            account['tokens'] += event['token_cost']
            account['model_usd'] += payload['cost'] if kind == 'MODEL_COMPLETED' else event['tool_cost']
            if kind == 'MODEL_COMPLETED' and payload.get('action') in ('message_agent', 'broadcast', 'wait', 'request_verification'):
                subtotal = coordination_actions.setdefault(payload['action'], {'decisions': 0, 'model_usd': 0.})
                subtotal['decisions'] += 1
                subtotal['model_usd'] += payload['cost']
        elif kind == 'TOOL_CALLED':
            account['tool_usd'] += event['tool_cost']
    workers = []
    for agent in agents:
        if agent['role'] != 'worker':
            continue
        actor = agent['id']
        h = handoffs.get(actor, {})
        files = {}
        for path, digest in h.get('files', {}).items():
            if not digest or hashes is None:
                files[path] = 'unconfirmed'
            elif path not in hashes:
                files[path] = 'absent from final'
            else:
                files[path] = 'retained exactly' if hashes[path] == digest else 'changed after handoff'
        evidence = []
        for ref in h.get('artifact_ids', []):
            evidence.append(dict(artifact=ref, delivered_to=sorted(names[a] for a in receipts.get((actor, ref), set())),
                                 read_by=sorted(names[a] for a in reads.get(ref, set()) - {actor})))
        file_readers = {path: sorted(names[a] for a in exact_reads.get((actor, path, digest), set()))
                        for path, digest in h.get('files', {}).items()}
        workers.append(dict(name=names[actor], assignment=agent['objective'], status=agent['status'],
                            returned_to=names.get(h.get('to')), files=files, file_readers=file_readers, evidence=evidence))
    return dict(run=directory.name, status=result['status'], verified=result['verified'], host_check=accepted,
                final_source_matched=hashes is not None, elapsed_seconds=result['elapsed_time'], cost=result['cost'],
                peer_sent=peer['peer_messages_sent'], peer_delivered=peer['peer_messages_delivered'],
                workers=workers, accounts=list(costs.values()), coordination_actions=coordination_actions)


def markdown(cards):
    lines = ['# Saved programming runs', '',
             '| Run | Outcome | Independent verification | Final host check | Peer messages delivered / sent | Seconds | Accounted cost |',
             '| --- | --- | --- | --- | --- | ---: | ---: |']
    for c in cards:
        lines.append(f"| {c['run']} | {c['status']} | {c['verified']} | {c['host_check'] or 'unconfirmed'} | "
                     f"{c['peer_delivered']} / {c['peer_sent']} | {c['elapsed_seconds']:.1f} | ${c['cost']['external_cost']:.4f} |")
    for c in cards:
        lines.extend(['', '## ' + c['run'], ''])
        for w in c['workers']:
            lines.extend([f"### {w['name']}", '', w['assignment'], '',
                          'Handoff recipient: ' + (w['returned_to'] or 'no handoff recorded') + '.', ''])
            for path, status in w['files'].items():
                readers = ', '.join(w['file_readers'][path]) or 'none recorded'
                lines.append(f"- `{path}` — {status}. Other agents that read these exact bytes: {readers}.")
            for e in w['evidence']:
                lines.append(f"- `{e['artifact']}` — Referring message delivered to {', '.join(e['delivered_to']) or 'no recorded recipient'}. "
                             f"Explicit artifact read by {', '.join(e['read_by']) or 'no recorded recipient'}.")
            lines.append('')
        lines.extend(['| Agent | Model requests | Tokens | Model cost | Tool cost |', '| --- | ---: | ---: | ---: | ---: |'])
        for a in c['accounts']:
            lines.append(f"| {a['name']} | {a['calls']} | {a['tokens']} | ${a['model_usd']:.4f} | ${a['tool_usd']:.4f} |")
        lines.extend(['', 'Model decisions selecting messaging, broadcast, wait or review requests (included above):', ''])
        for action, subtotal in sorted(c['coordination_actions'].items()):
            count = subtotal['decisions']
            lines.append(f"- `{action}` — {count} {'decision' if count == 1 else 'decisions'}, ${subtotal['model_usd']:.4f}.")
        if not c['coordination_actions']:
            lines.append('None recorded.')
    lines.extend(['', 'File retention compares handoff bytes with the completed program. Explicit reads and '
                  'message receipts show exposure. Whether a message changed a decision requires separate evidence. '
                  'Decision costs identify which action the model selected. Reasoning inside other turns and '
                  'time spent coordinating are unmeasured.'])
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
