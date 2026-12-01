"""Host-recorded file handoffs, message timing and settled programming costs."""
import hashlib

from .collaboration_report import observations
from .identity import agent_names
from .sandbox import source_snapshot
from .tools import PolicyDenied


def version_readers(events, handoffs, worker_ids):
    """Match successful full-file reads after an observed write or handoff of those bytes."""
    versions, pending, readers = {}, {}, {}
    worker_reads = {}
    total = repeats = shared = 0
    for event in events:
        kind, actor, payload = event['event_type'], event['agent_id'], event['payload']
        if kind == 'TASK_RESUMED':
            pending.clear()
        elif kind == 'FILE_HANDOFF_RECORDED':
            h = payload['record']
            for path, digest in h['files'].items():
                if digest:
                    versions.setdefault((path, digest), set()).add(h['from'])
        elif kind == 'TOOL_CALLED':
            pending[actor] = payload.get('arguments', {}).get('path') if payload['tool'] == 'read_file' else None
        elif kind == 'TOOL_FAILED':
            pending.pop(actor, None)
        elif kind == 'TOOL_COMPLETED':
            path = pending.pop(actor, None)
            result = payload['result']
            if (payload['tool'] in ('edit_file', 'write_file') and isinstance(result, dict)
                    and result.get('changed') and result.get('path') and result.get('sha256')):
                version = (result['path'], result['sha256'])
                if handoffs.get(actor, {}).get('files', {}).get(version[0]) == version[1]:
                    versions.setdefault(version, set()).add(actor)
            elif payload['tool'] == 'read_file' and path and isinstance(result, str):
                version = (path, hashlib.sha256(result.encode('utf-8')).hexdigest())
                if actor in worker_ids:
                    total += 1
                    previous = worker_reads.setdefault(version, set())
                    if actor in previous:
                        repeats += 1
                    elif previous:
                        shared += 1
                    previous.add(actor)
                for worker in versions.get(version, set()) - {actor}:
                    readers.setdefault((worker, *version), set()).add(actor)
    return readers, dict(successful_reads=total, distinct_file_versions=len(worker_reads),
                         same_worker_rereads=repeats, additional_worker_first_reads=shared)


def file_retention(path, digest, final_hashes, changed_label):
    if not digest or final_hashes is None:
        return 'unconfirmed'
    if path not in final_hashes:
        return 'absent from final'
    return 'retained exactly' if final_hashes[path] == digest else changed_label


def edits_after_delivery(events, names, final_hashes=None):
    """Pair each receipt with the recipient's first later decision that changed a file."""
    sent, pending, requests, writing = {}, {}, {}, {}
    delivered = set()
    rows = []
    for seq, event in enumerate(events, 1):
        kind, actor, p = event['event_type'], event['agent_id'], event['payload']
        if kind == 'MESSAGE_SENT':
            message = p['record']
            sent[message['id']] = message
        elif kind == 'MESSAGES_DELIVERED':
            for ref in p['ids']:
                message = sent.get(ref)
                if message and message['to'] == actor and ref not in delivered:
                    delivered.add(ref)
                    pending.setdefault(actor, []).append((seq, ref))
        elif kind == 'TASK_RESUMED':
            requests.clear()
            writing.clear()
        elif kind == 'MODEL_REQUESTED':
            requests[actor] = seq
            writing.pop(actor, None)
        elif kind == 'TOOL_CALLED' and p['tool'] in ('write_file', 'edit_file') and actor in requests:
            writing[actor] = (requests[actor], p['tool'])
        elif kind == 'TOOL_FAILED':
            writing.pop(actor, None)
        elif kind == 'TOOL_COMPLETED':
            call = writing.pop(actor, None)
            result = p['result']
            if not (call and p['tool'] == call[1] and isinstance(result, dict)
                    and result.get('changed') and result.get('path')):
                continue
            later = []
            for received, ref in pending.get(actor, []):
                if received >= call[0]:
                    later.append((received, ref))
                    continue
                message = sent[ref]
                excerpt = ' '.join(message.get('message', '').split())
                retention = file_retention(result['path'], result.get('sha256'), final_hashes, 'changed after edit')
                rows.append(dict(sender=names.get(message['from'], message['from']), recipient=names.get(actor, actor),
                                 message_id=ref, excerpt=excerpt if len(excerpt) <= 160 else excerpt[:159] + '…',
                                 delivered=received, request=call[0], write=seq, path=result['path'],
                                 edit_sha256=result.get('sha256'), final_file_version=retention))
            pending[actor] = later
    return rows


def programming_scorecard(data, files_dir, run):
    events = data['events']
    results = data['results']
    if not results or not events or events[-1]['event_type'] not in ('CHECKPOINT_SAVED', 'TASK_COMPLETED'):
        return None
    task = next((e['payload'] if e['event_type'] == 'TASK_STARTED' else e['payload']['task']
                 for e in reversed(events) if e['event_type'] in ('TASK_STARTED', 'TASK_RESUMED')), {})
    if not task.get('context', {}).get('python_sandbox') or data.get('integrity') is not True:
        return None
    agents = data['agents']
    handoffs = {}
    host = []
    for event in events:
        if event['event_type'] == 'FILE_HANDOFF_RECORDED':
            record = event['payload']['record']
            handoffs[record['from']] = record
        elif event['event_type'] == 'HOST_ACCEPTANCE_RECORDED':
            host.append(event['payload']['record'])
    result = results[-1]
    final = result.get('answer_or_artifact')
    programs = [a for a in final.get('artifacts', []) if isinstance(a, dict) and a.get('type') == 'program'
                and isinstance(a.get('content'), dict)] if result['status'] == 'completed' and isinstance(final, dict) else []
    final_digest = programs[0]['content'].get('source_snapshot_sha256') if len(programs) == 1 else None
    hashes = None
    if final_digest:
        try:
            if files_dir.is_dir():
                _, manifest, digest = source_snapshot(files_dir)
                if digest == final_digest:
                    hashes = {f['path']: f['sha256'] for f in manifest}
        except (ValueError, OSError, PolicyDenied):
            pass  # Missing, unreadable or no longer exportable source leaves retention unconfirmed.
    accepted = next((r['status'] for r in reversed(host) if final_digest and r['source_snapshot_sha256'] == final_digest), None)
    peer = observations(data)
    names = agent_names(agents)
    exact_reads, read_counts = version_readers(events, handoffs, {a['id'] for a in agents if a['role'] == 'worker'})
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
        files = {path: file_retention(path, digest, hashes, 'changed after handoff')
                 for path, digest in h.get('files', {}).items()}
        evidence = []
        for ref in h.get('artifact_ids', []):
            evidence.append(dict(artifact=ref, delivered_to=sorted(names[a] for a in receipts.get((actor, ref), set())),
                                 read_by=sorted(names[a] for a in reads.get(ref, set()) - {actor})))
        file_readers = {path: sorted(names[a] for a in exact_reads.get((actor, path, digest), set()))
                        for path, digest in h.get('files', {}).items()}
        workers.append(dict(name=names[actor], assignment=agent['objective'], status=agent['status'],
                            returned_to=names.get(h.get('to')), files=files, file_readers=file_readers, evidence=evidence))
    return dict(run=run, status=result['status'], verified=result['verified'], host_check=accepted,
                final_source_matched=hashes is not None, elapsed_seconds=result['elapsed_time'], cost=result['cost'],
                peer_sent=peer['peer_messages_sent'], peer_delivered=peer['peer_messages_delivered'],
                workers=workers, accounts=list(costs.values()), coordination_actions=coordination_actions, worker_reads=read_counts,
                messages_before_edits=edits_after_delivery(events, names, hashes))


def detail_markdown(c):
    host = c['host_check']
    check = f"The host check recorded **{host}** for the delivered source." if host else "The delivered source has no confirmed host check."
    lines = [f"Workers received {c['peer_delivered']} of {c['peer_sent']} direct peer messages. {check}", '']
    reads = c.get('worker_reads')
    if reads:
        lines.extend([f"Workers made {reads['successful_reads']} successful full-file reads across {reads['distinct_file_versions']} distinct path/content pairs. "
                      f"A worker reread its own previously seen version {reads['same_worker_rereads']} time(s). "
                      f"An additional worker first read a version already seen by a peer {reads['additional_worker_first_reads']} time(s). "
                      "Shared reads can support independent work or review.", ''])
    if not c['final_source_matched']:
        lines.extend(['File retention is unconfirmed. It requires a completed program and saved files matching its source hash.', ''])
    if not c['workers']:
        lines.extend(['No worker agents were recorded.', ''])
    for w in c['workers']:
        lines.extend([f"### {w['name']}", '', w['assignment'], '',
                      f"Handed off to {w['returned_to']}." if w['returned_to'] else "No handoff was recorded.", ''])
        for path, status in w['files'].items():
            readers = ', '.join(w['file_readers'][path]) or 'none recorded'
            lines.append(f"- `{path}` — {status}. Other agents that read these exact bytes: {readers}.")
        for e in w['evidence']:
            lines.append(f"- `{e['artifact']}` — Referring message delivered to {', '.join(e['delivered_to']) or 'no recorded recipient'}. "
                         f"Explicit artifact read by {', '.join(e['read_by']) or 'no recorded recipient'}.")
        lines.append('')
    lines.extend(['### Messages received before file changes', ''])
    if c['messages_before_edits']:
        lines.extend(["Each message is paired with the recipient’s first file change from a model request started after delivery. "
                      "Event numbers give the order in this task’s trace. Timing alone cannot establish influence.", ''])
        for row in c['messages_before_edits']:
            lines.append(f"- {row['sender']} → {row['recipient']} at event {row['delivered']}. "
                         f"Request {row['request']} changed `{row['path']}` at event {row['write']}. "
                         f"File version in the delivered program: {row.get('final_file_version', 'unconfirmed')}. "
                         f"{row['excerpt']} (`{row['message_id']}`)")
    else:
        lines.append('No message receipt could be paired with a later file change by its recipient.')
    lines.extend(['', '### Cost by agent', '', '| Agent | Model requests | Tokens | Model cost | Tool cost |',
                  '| --- | ---: | ---: | ---: | ---: |'])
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
