"""Durable host-enforced file assignments for the shared program workspace."""
import hashlib

from .tools import PolicyDenied


class FileOwnership:
    def __init__(self, controller, workspace):
        self.c, self.workspace = controller, workspace
        assignments = controller.task.context.get('fixed_file_assignments')
        if assignments is not None:
            count = controller.exploration.config.workers if controller.exploration.config else len(controller.task.fixed_subtasks)
            if not isinstance(assignments, list) or len(assignments) != count:
                raise ValueError('fixed_file_assignments must align with the fixed worker population')
            paths = [p for group in assignments for p in self.paths(group)]
            self.check_collisions(paths)

    def state(self):
        return next(iter(self.c.store.records(self.c.id, 'file_ownership')),
                    {'id': 'workspace', 'owners': {}, 'scopes': {}})

    def paths(self, paths):
        if not isinstance(paths, list) or len(paths) > 200:
            raise ValueError('files must be a list of at most 200 relative file paths')
        result = []
        for path in paths:
            self.workspace.path(path)
            if any(not p for p in path.split('/')) or len(path) > 500:
                raise ValueError('Use canonical relative file paths')
            result.append(path)
        self.check_collisions(result)
        return result

    @staticmethod
    def check_collisions(paths):
        seen = []
        for path in paths:
            key = path.casefold()
            if any(key == old or key.startswith(old + '/') or old.startswith(key + '/') for old in seen):
                raise PolicyDenied('File assignments overlap, including case aliases or file/directory prefixes')
            seen.append(key)

    def save(self, state, event, agent):
        self.c.store.put(self.c.id, 'file_ownership', state, event, agent.id)

    def remaining(self, parent, worker_id):
        worker = self.c.agents.get(worker_id)
        if not worker or worker.role != 'worker' or worker.status != 'blocked' or worker.parent_id != parent.id:
            raise PolicyDenied('Recovery requires a blocked worker supervised by this agent')
        state = self.state()
        paths = sorted(path for path, owner in state['owners'].items() if owner == worker.id)
        if not paths:
            raise PolicyDenied('Blocked worker has no remaining file assignments')
        return worker, paths

    def validate_assignment(self, actor, files, target=None):
        from .runtime import TERMINAL
        files = self.paths(files)
        if actor.role == 'verifier':
            raise PolicyDenied('Verifiers cannot assign or own writable files')
        if target and (target.role == 'verifier' or target.status in TERMINAL
                       or (target.id != actor.id and target.parent_id != actor.id)):
            raise PolicyDenied('Assign files only to yourself or an active direct child producer')
        state = self.state()
        scope = state['scopes'].get(actor.id)
        for path in files:
            if scope is not None and path not in scope:
                raise PolicyDenied('Assignment is outside your own assigned files')
            for existing, owner in state['owners'].items():
                if path != existing and (path.casefold() == existing.casefold()
                        or path.casefold().startswith(existing.casefold() + '/')
                        or existing.casefold().startswith(path.casefold() + '/')):
                    raise PolicyDenied('Use the existing canonical path; assignments cannot overlap')
                if path != existing or owner == actor.id or (target and owner == target.id):
                    continue
                previous = self.c.agents[owner]
                while previous.status in TERMINAL and previous.parent_id not in {None, actor.id}:
                    previous = self.c.agents[previous.parent_id]
                if previous.parent_id != actor.id or previous.status not in TERMINAL:
                    raise PolicyDenied(f'{path} belongs to active/other agent {owner}; wait for its handoff or cancel your child branch before taking over')
        if len(set(state['owners']) | set(files)) > 200:
            raise PolicyDenied('Workspace ownership is limited to 200 files')
        return files

    def assign(self, actor, agent_id, files):
        target = self.c.agents.get(agent_id)
        if target is None:
            raise ValueError('Unknown file assignment recipient')
        files = self.validate_assignment(actor, files, target)
        if not {'write_file', 'edit_file'}.intersection(target.tools) and files:
            raise PolicyDenied('Recipient has no file writing tools')
        state = self.state()
        for path in files:
            state['owners'][path] = target.id
        if target.id != self.c.root_id:
            state['scopes'][target.id] = sorted(set(state['scopes'].get(target.id, [])) | set(files))
        self.save(state, 'FILES_ASSIGNED', actor)
        return {'agent_id': target.id, 'files': files}

    def before_write(self, agent, name, arguments):
        if name not in {'write_file', 'edit_file'}:
            return
        if agent.role == 'verifier':
            raise PolicyDenied('Verifiers cannot modify program source')
        path = self.paths([arguments.get('path')])[0]
        if (self.c.exchange.accounted and name == 'write_file' and path.lower().endswith('.py')
                and isinstance(arguments.get('content'), str) and arguments['content'].strip() == 'KEEP'):
            raise PolicyDenied('KEEP is not Python source. Omit the write to retain the saved file.')
        state = self.state()
        scope = state['scopes'].get(agent.id)
        if scope is not None and path not in scope:
            raise PolicyDenied('Write outside assigned files. Ask your parent to assign_files or send it a proposed change.')
        for existing, owner in state['owners'].items():
            if path.casefold() == existing.casefold():
                if path == existing and owner != agent.id and self.c.exchange.accounted and agent.id == self.c.root_id:
                    child = self.c.agents.get(owner)
                    if (child and child.parent_id == agent.id and child.role == 'worker'
                            and child.status in ('blocked', 'failed')):
                        # Reuse the regular, synchronous scope and collision checks for this path only.
                        self.assign(agent, agent.id, [path])
                        self.c.emit('STOPPED_FILE_RECLAIMED', {'path': path, 'previous_owner': owner,
                                    'status': child.status, 'tool': name}, agent)
                        return
                if path != existing or owner != agent.id:
                    raise PolicyDenied(f'{existing} is owned by {owner}. Wait for handoff; use assign_files to take over a stopped child branch.')
                return
            if path.casefold().startswith(existing.casefold() + '/') or existing.casefold().startswith(path.casefold() + '/'):
                raise PolicyDenied('File/directory ownership paths overlap')
        if len(state['owners']) >= 200:
            raise PolicyDenied('Workspace ownership is limited to 200 files')
        state['owners'][path] = agent.id
        self.save(state, 'FILE_CLAIMED', agent)

    def complete(self, agent, artifact_ids, summary):
        from .runtime import TERMINAL
        if agent.parent_id is None:
            return
        if any(a.parent_id == agent.id and a.status not in TERMINAL for a in self.c.agents.values()):
            raise PolicyDenied('Wait for or cancel your child agents before handing off')
        state = self.state()
        paths = [p for p, owner in state['owners'].items() if owner == agent.id]
        own = [a for a in artifact_ids if self.c._artifact(a)['author'] == agent.id]
        if (paths or agent.id in state['scopes']) and not own:
            raise PolicyDenied('Publish your own handoff artifact with interfaces, tests and limitations; complete with its artifact ID')
        if not paths and not own:
            return
        hashes = {}
        for path in paths:
            target = self.workspace.path(path)
            hashes[path] = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None
        if self.c.program_delivery:
            self.c.program_delivery.program.worker_regressions.capture(agent, hashes)
        # Completion and transfers are synchronous: no other model action can
        # interleave between this handoff and marking the producer completed.
        parent = self.c.agents[agent.parent_id]
        if parent.status not in TERMINAL and len(self.c.mailboxes[parent.id]) < 100:
            self.c._notify_parent(agent, 'Completed subtask: ' + summary[:1500]
                         + '\nFiles returned for integration: ' + ', '.join(paths)[:3500],
                         type='HANDOFF', artifact_refs=own)
        for path in paths:
            state['owners'][path] = parent.id
        self.save(state, 'FILES_HANDED_OFF', agent)
        self.c.store.put(self.c.id, 'file_handoff', {
            'id': agent.id, 'from': agent.id, 'to': parent.id, 'files': hashes,
            'artifact_ids': own, 'summary': summary,
            'note': 'Host-observed bytes at handoff; correctness still requires integration and review.'
        }, 'FILE_HANDOFF_RECORDED', agent.id)

    def context(self, agent):
        if agent.role == 'verifier':
            return {'read_only': True}
        state = self.state()
        return {'owners': state['owners'], 'assigned_files': state['scopes'].get(agent.id),
                'blocked_assignments': {child.id: sorted(p for p,v in state['owners'].items() if v == child.id)
                    for child in self.c.agents.values() if child.status == 'blocked' and child.parent_id == agent.id
                    and child.id in state['owners'].values()},
                'writable_owned_files': [p for p, owner in state['owners'].items() if owner == agent.id],
                'handoffs': [h for h in self.c.store.records(self.c.id, 'file_handoff')
                             if agent.id in {h['from'], h['to']}][-10:],
                'rule': 'Assigned workers may write only their files. Unassigned files are claimed on first write. '
                        'Other agents cannot overwrite owned files. complete_agent with your handoff artifact '
                        'returns files to your parent and sends a HANDOFF. assign_files can assign your files '
                        'to direct children or reclaim files of a stopped descendant branch. In adaptive programming, '
                        'spawn_agent with recover_worker_id takes just that blocked worker\'s remaining files and tools.'}
