"""Host-observed programming activity, not a model's claim of completion."""
import copy
import hashlib

from .store import canonical


class ProgramProgress:
    WINDOW = 12
    WARN_AFTER = 3
    STOP_AFTER = 6

    def __init__(self, workflow):
        self.workflow = workflow
        self.c = workflow.controller

    def state(self, agent):
        state = next((r for r in self.c.store.records(self.c.id, 'progress') if r['id'] == agent.id),
                    {'id': agent.id, 'seen': [], 'repeated_actions': 0, 'writes': {}, 'last_action': None})
        resume_id = next((e['event_id'] for e in reversed(self.c.store.events(self.c.id))
                          if e['event_type'] == 'TASK_RESUMED'), None)
        if state.get('resume_id') != resume_id:
            state.update(seen=[], repeated_actions=0, unadvanced_file_updates=0,
                         worker_file_updates=0, missing_files=None, warning=None, resume_id=resume_id)
        return state

    def observe(self, agent, action, args, result):
        state = self.state(agent)
        token = None
        rewrote = False
        name = args.get('name') if action == 'call_tool' else None
        if action == 'call_tool':
            name, arguments = args.get('name'), args.get('arguments', {})
            if name in {'write_file', 'edit_file', 'read_file', 'list_files', 'run_tests', 'run_check', 'run_python'}:
                identity = {'tool': name, 'arguments': arguments}
                if isinstance(result, dict) and result.get('error_type'):
                    # Retrying the same invalid call on the same files is not progress.
                    identity.update(error_type=result['error_type'], source=self.workflow.state()[1])
                elif name in {'write_file', 'edit_file'} and isinstance(result, dict) and result.get('sha256'):
                    identity = {'tool': 'file_update', 'path': result['path'], 'sha256': result['sha256']}
                    rewrote = result['path'] in state['writes']
                    state['writes'][result['path']] = result['sha256']
                    # All source snapshots are bounded; avoid a separate unbounded index.
                    state['writes'] = dict(list(state['writes'].items())[-200:])
                elif name in {'run_tests', 'run_check', 'run_python'} and isinstance(result, dict):
                    identity['source'] = result.get('snapshot_sha256')
                    identity['success'] = result.get('success')
                else:
                    identity['result'] = result
                token = hashlib.sha256(canonical(identity).encode()).hexdigest()
                state['last_action'] = name
        elif action in {'publish_program', 'complete_program'}:
            identity = {'action': action, 'arguments': args, 'artifact_id': result.get('id'),
                        'error_type': result.get('error_type'), 'source': self.workflow.state()[1]}
            token = hashlib.sha256(canonical(identity).encode()).hexdigest()
            state['last_action'] = action
        elif action in {'read_workspace', 'query_agents', 'read_message', 'read_context'}:
            observed = result
            if action == 'read_context' and isinstance(result, dict):
                observed = copy.deepcopy(result)
                workflow = observed.get('host_workflow', {})
                # Polling the counter itself or dwindling budget isn't new work.
                workflow.pop('progress', None)
                workflow.pop('review_planning', None)
            token = hashlib.sha256(canonical({'action': action, 'arguments': args, 'result': observed}).encode()).hexdigest()
            state['last_action'] = action
        repeated = token is not None and token in state['seen']
        state['repeated_actions'] = state['repeated_actions'] + 1 if repeated else 0
        if token:
            state['seen'] = (state['seen'] + [token])[-self.WINDOW:]
        if agent.role in {'worker', 'synthesizer'}:
            if name in {'write_file', 'edit_file'} and not result.get('error_type'):
                state['worker_file_updates'] = state.get('worker_file_updates', 0) + 1 if rewrote else 0
            elif ((name in {'run_tests', 'run_check', 'run_python'} and not repeated and not result.get('error_type'))
                  or (action == 'publish_artifact' and not result.get('error_type'))):
                state['worker_file_updates'] = 0
        if agent.id == self.c.root_id and name in {'write_file', 'edit_file'} and not result.get('error_type'):
            from .sandbox import source_snapshot
            missing = self.workflow.missing_files(source_snapshot(self.workflow.workspace.root)[0])
            state['unadvanced_file_updates'] = state.get('unadvanced_file_updates', 0) + 1 if missing and missing == state.get('missing_files') else 0
            state['missing_files'] = missing
        elif action != 'call_tool' or (name in {'run_tests', 'run_check', 'run_python'} and not repeated):
            state['unadvanced_file_updates'] = 0
        state['warning'] = ("Repeated actions are not advancing the work. Read the saved failure, check the "
                            "public requirements, and choose a different next step: fix the actual defect, "
                            "finish a missing file, send a concrete handoff, or ask an active teammate for help. "
                            "Do not rerun identical tests or rewrite the same bytes without a reason.") if state['repeated_actions'] >= self.WARN_AFTER else None
        if state.get('unadvanced_file_updates', 0) >= 6:
            state['warning'] = ('The lead keeps rewriting files while required deliverables remain missing. '
                                'Finish or delegate the missing files before polishing these modules again: '
                                + ', '.join(state['missing_files']))
        if state.get('worker_file_updates', 0) >= 4:
            state['warning'] = ('Repeated worker file updates without an execution check or published handoff. '
                                'Check the assigned work, publish an artifact with actual results, then complete; do not keep polishing.')
        self.c.store.put(self.c.id, 'progress', state, 'PROGRESS_UPDATED', agent.id)
        if state['repeated_actions'] >= self.STOP_AFTER:
            return ('Stopped after six consecutive repeated programming actions without a new observed result. '
                    'Saved work and usage are retained. Review the latest failure and coordinate a different approach before continuing.')
        if state.get('unadvanced_file_updates', 0) >= 12:
            return ('Paused after twelve lead file updates without reducing missing deliverables or performing a new execution check. '
                    'Saved work and usage are retained. Finish or delegate the missing files before continuing: '
                    + ', '.join(state['missing_files']))
        if state.get('worker_file_updates', 0) >= 8:
            return ('Stopped after eight worker file updates without an execution check or published handoff. '
                    'Files and usage are retained; parent can inspect and reclaim the stopped branch.')

    def context(self, agent):
        state = self.state(agent)
        return {'consecutive_repeated_actions': state['repeated_actions'], 'warning': state.get('warning'),
                'pause_after': self.STOP_AFTER, 'window': self.WINDOW,
                'file_updates_without_new_deliverable': state.get('unadvanced_file_updates', 0),
                'worker_rewrites_without_check_or_handoff': state.get('worker_file_updates', 0),
                'missing_deliverable_pause_after': 12,
                'last_action': state['last_action']}

    def contributions(self, agent, files):
        # Fresh reviewers never receive producer activity or handoff summaries.
        if agent.role == 'verifier' or not self.c.task.features.agent_visibility:
            return []
        hashes = {path: hashlib.sha256(body.encode()).hexdigest() for path, body in files.items()}
        records = {r['id']: r for r in self.c.store.records(self.c.id, 'progress')}
        artifacts = self.c.store.records(self.c.id, 'artifact')
        rows = []
        for other in self.c.agents.values():
            if other.role not in {'worker', 'synthesizer'}:
                continue
            own = [a['id'] for a in artifacts if a['author'] == other.id]
            if not self.c.task.features.shared_workspace:
                refs = {ref for m in self.c.store.records(self.c.id, 'message') if m['to'] == agent.id for ref in m['artifact_refs']}
                own = [id_ for id_ in own if id_ in refs or other.id == agent.id]
            writes = records.get(other.id, {}).get('writes', {})
            rows.append({'agent_id': other.id, 'status': other.status, 'artifact_ids': own[-10:],
                         'observed_files': [{'path': path, 'matches_last_write': hashes.get(path) == digest}
                                            for path, digest in list(writes.items())[-20:]],
                         'note': 'Observed file activity is not proof of correctness; inspect artifacts and integrate tests.'})
        return rows
