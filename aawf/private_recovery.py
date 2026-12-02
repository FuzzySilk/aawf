"""Reconcile authenticated private SQLite mutations inside the dashboard execution lease."""
import json

from .file_recovery import digest, save_intent
from .private_sources import replacement
from .store import canonical
from .tools import PolicyDenied


def fingerprint(content):
    return None if content is None else digest(content.encode('utf-8'))


def prepare(controller, agent, tool, arguments):
    private = controller.private_sources
    if agent.role == 'verifier' or tool is not private.registry.get(tool.name) or tool.cost:
        return None
    files = private.files(agent)
    try:
        content = replacement(files, tool.name, arguments)
    except (ValueError, PolicyDenied):
        return None
    intent = save_intent(controller, agent, fingerprint(files.get(arguments['path'])), fingerprint(content))
    return dict(intent, workspace='private')


def files_at(seed, events, actor):
    files = seed.copy()
    versions = {}
    for event in events:
        if event['event_type'] == 'PRIVATE_FILE_WRITTEN' and event['agent_id'] == actor:
            record = event['payload']['record']
            if record['author'] != actor or record['id'] != actor + '/' + record['path']:
                raise ValueError('Private write ownership differs from its audit record.')
            files[record['path']] = record['content']
            versions[record['id']] = record
    return files, versions


def current_files(store, task, seed, events, actor):
    files, versions = files_at(seed, events, actor)
    actual = {r['id']:r for r in store.records(task, 'private_file') if r['author'] == actor}
    if versions != actual:
        raise ValueError('Private file versions differ from their audited history.')
    return files


def confirm(store, task, receipt, seed):
    files = current_files(store, task, seed, store.events(task), receipt['agent_id'])
    if fingerprint(files.get(receipt['path'])) != receipt['observed_sha256']:
        raise ValueError('Private file changed after reconciliation.')


def reconcile_private(store, task, events, call, intent):
    # The enclosing BEGIN IMMEDIATE also covers the retried mutation and its receipt.
    actor = call['agent_id']
    payload = call['payload']
    args, name = payload['arguments'], payload['tool']
    row = store.db.execute('SELECT state FROM write_recovery WHERE task=?', (task,)).fetchone()
    if not row or digest(row[0].encode()) != intent['state_hash']:
        raise ValueError('Cannot authenticate the pending private mutation.')
    state = json.loads(row[0])
    seed = state['task']['context']['private_source_files']
    agent = next(a for a in state['agents'] if a['id'] == actor)
    if state['id'] != task or agent['role'] == 'verifier' or name not in agent['tools']:
        raise ValueError('Private write authority differs from the saved invocation.')
    idx = next(i for i,e in enumerate(events) if e['event_id'] == call['event_id'])
    before, _ = files_at(seed, events[:idx], actor)
    path = args['path']
    expected = replacement(before, name, args)
    record = dict(id=actor+'/'+path, author=actor, path=path, content=expected)
    if fingerprint(before.get(path)) != intent['before'] or fingerprint(expected) != intent['expected']:
        raise ValueError('Private mutation differs from the saved intent.')
    tail = events[idx+1:]
    landed = bool(tail and tail[0]['event_type'] == 'PRIVATE_FILE_WRITTEN')
    if landed:
        if tail[0]['agent_id'] != actor or tail[0]['payload'] != dict(kind='private_file',record=record):
            raise ValueError('Private write receipt does not match the original actor and bytes.')
        tail = tail[1:]
    if tail and (len(tail) != 1 or tail[0]['event_type'] != 'TOOL_COMPLETED'
                 or tail[0]['payload'].get('write_call_id') != call['event_id'] or tail[0]['agent_id'] != actor):
        raise ValueError('Additional activity requires inspection before private write recovery.')
    current = current_files(store, task, seed, events, actor).get(path)
    retried = not landed and before.get(path) != expected
    if current != (expected if landed else before.get(path)) or (retried and tail):
        raise ValueError('Private write outcome conflicts with its receipt.')
    if retried:
        store._put_record(task, 'private_file', record, 'PRIVATE_FILE_WRITTEN', actor)
    message = ('The interrupted private mutation was applied once during recovery.' if retried
               else 'The intended private contents were already present. No retry was needed.')
    receipt = dict(tool=name, workspace='private', call_id=call['event_id'], agent_id=actor,
                   path=path, outcome='expected_bytes_present', retried=retried,
                   observed_sha256=intent['expected'], message=message)
    if intent['observation_only']:
        receipt.update(has_checkpoint=True, message=message+' Concurrent activity requires inspection.')
        store._event(task, 'FILE_EFFECT_OBSERVED', receipt, actor)
        status = 'interrupted'
    else:
        state['reconciled_write'] = receipt
        state['recovered_edit_guard'] = dict(actor=actor,tool=name,path=path,
                                            sha256=intent['expected'],args_hash=digest(canonical(args).encode()))
        agent['last_result'] = {'reconciled_write':receipt}
        agent['summary'] = message
        store._put_record(task, 'checkpoint', state, 'CHECKPOINT_SAVED')
        status = 'paused'
    store.db.commit()
    return status, receipt['message']
