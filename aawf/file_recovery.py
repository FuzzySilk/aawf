"""Reconcile an interrupted built-in file write in a host-owned workspace."""
import hashlib
import json
import stat
import time

from .continuation import checkpoint_state
from .store import canonical
from .tools import FileWorkspace, PolicyDenied


def digest(data):
    return hashlib.sha256(data).hexdigest()


def observed(workspace, path):
    target = workspace.path(path)
    try:
        mode = target.stat().st_mode
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(mode):
        raise ValueError('Expected a regular workspace file')
    with target.open('rb') as stream:
        data = stream.read(workspace.max_bytes + 1)
    if len(data) > workspace.max_bytes:
        raise ValueError('File exceeds inspection limit')
    return digest(data)


def prepare(controller, agent, tool, arguments):
    workspace = controller.recovery_workspace
    if type(workspace) is not FileWorkspace or tool.handler not in (workspace.write, workspace.edit) or tool.cost:
        return None
    try:
        if tool.handler == workspace.edit:
            if set(arguments) != {'path', 'old_text', 'new_text'}:
                return None
            original = workspace.read(arguments['path'])
            before = digest(original.encode('utf-8'))
            data = workspace.edited_content(original, arguments['old_text'], arguments['new_text']).encode('utf-8')
        else:
            if set(arguments) != {'path', 'content'} or not isinstance(arguments['content'], str):
                return None
            before = observed(workspace, arguments['path'])
            data = arguments['content'].encode('utf-8')
        if len(data) > workspace.max_bytes:
            return None
    except (OSError, ValueError, PolicyDenied):
        return None
    return save_intent(controller, agent, before, digest(data))


def save_intent(controller, agent, before, expected):
    concurrent = agent.id != controller.root_id or any(peer.status != 'completed' for peer in controller.agents.values() if peer.id != agent.id)
    state = checkpoint_state(controller, time.monotonic() - controller.started, 'paused')
    body = canonical(state)
    # Only the latest pending write can be recovered. Bind this private snapshot
    # to the append-only call event without copying agent history into every event.
    db = controller.store.db
    with db:
        db.execute('CREATE TABLE IF NOT EXISTS write_recovery (task TEXT PRIMARY KEY, state TEXT NOT NULL)')
        db.execute('INSERT OR REPLACE INTO write_recovery VALUES(?,?)', (controller.id, body))
    return {'version': 1, 'before': before, 'expected': expected, 'state_hash': digest(body.encode()), 'observation_only': concurrent}


def reconcile(store, task_id, workspace):
    """Called with the dashboard execution lease. Never invokes the tool."""
    store.db.execute('BEGIN IMMEDIATE')
    try:
        if not store.verify_integrity():
            raise ValueError('Write inspection stopped because the audit chain failed verification.')
        events = store.events(task_id)
        if not events:
            raise ValueError('The recorded write is missing from this trace.')
        tail = events[-1]
        call = tail
        if tail['event_type'] == 'PRIVATE_FILE_WRITTEN':
            call = events[-2] if len(events) > 1 else {}
            if call.get('event_type') != 'TOOL_CALLED' or call['agent_id'] != tail['agent_id']:
                raise ValueError('No matching interrupted private write.')
        if tail['event_type'] == 'TOOL_COMPLETED':
            call = next((e for e in reversed(events[:-1]) if e['event_id'] == tail['payload'].get('write_call_id')), {})
            if not call or call['agent_id'] != tail['agent_id']:
                raise ValueError('Missing matching write invocation.')
        payload = call['payload']
        intent = payload.get('write_intent', {})
        if call['event_type'] != 'TOOL_CALLED' or payload.get('tool') not in ('edit_file', 'write_file') or intent.get('version') != 1:
            raise ValueError('No eligible pending file write at the end of this trace.')
        path = payload['arguments']['path']
        if intent.get('workspace') == 'private':
            from .private_recovery import reconcile_private
            return reconcile_private(store, task_id, events, call, intent)
        if workspace is None:
            raise ValueError('Workspace directory is missing.')
        current = observed(workspace, path)
        if current == intent['expected']:
            outcome = 'expected_bytes_present'
            message = 'The intended file contents are present. Continue with the next step.'
        elif current == intent['before'] and tail['event_type'] != 'TOOL_COMPLETED':
            outcome = 'original_state_present'
            message = 'The original file state is present. Inspect it and decide whether a fresh write is needed.'
        else:
            raise ValueError('File contents conflict with the write evidence. Inspect the workspace before recovery.')
        receipt = {'tool': payload['tool'], 'call_id': call['event_id'], 'agent_id': call['agent_id'], 'path': path, 'outcome': outcome,
                   'observed_sha256': current, 'message': message}
        if intent.get('observation_only'):
            receipt['has_checkpoint'] = bool(intent.get('state_hash'))
            receipt['message'] = ('Recovery inspection found the intended file contents.' if current == intent['expected']
                                  else 'Recovery inspection found the original file state.') + ' Concurrent work remains interrupted; reservations are preserved.'
            store.event(task_id, 'FILE_EFFECT_OBSERVED', receipt, call['agent_id'])
            return 'interrupted', receipt['message']
        row = store.db.execute('SELECT state FROM write_recovery WHERE task=?', (task_id,)).fetchone()
        if not row or digest(row[0].encode()) != intent['state_hash']:
            raise ValueError('The saved write checkpoint could not be authenticated against the trace.')
        state = json.loads(row[0])
        state['reconciled_write'] = receipt
        actor = next(a for a in state['agents'] if a['id'] == call['agent_id'])
        if outcome == 'expected_bytes_present':
            state['recovered_edit_guard'] = dict(actor=call['agent_id'], tool=payload['tool'], path=path,
                args_hash=digest(canonical(payload['arguments']).encode()), sha256=current)
        actor['last_result'] = {'reconciled_write': receipt}
        actor['summary'] = message
        store.put(task_id, 'checkpoint', state, 'CHECKPOINT_SAVED')
        return 'paused', message
    finally:
        store.db.rollback()


def confirm_observation(directory, receipt):
    files = FileWorkspace(directory).path('files')
    if not files.is_dir() or observed(FileWorkspace(files), receipt['path']) != receipt['observed_sha256']:
        raise ValueError('File changed after reconciliation. Inspect the workspace before continuing.')
