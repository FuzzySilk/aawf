"""Event-driven peer waits; notification is not permission to restart an agent."""
import asyncio

from .tools import PolicyDenied


class PeerWaits:
    def __init__(self, controller):
        self.c = controller
        self.waiters = {}
        self.generation = 0
        self.observed = {}
        self.publications = {}

    def observed_context(self, agent):
        self.observed[agent.id] = self.generation

    def message_arrived(self, recipient_id):
        if recipient_id in self.waiters and self.progress_targets(self.waiters[recipient_id]['targets']):
            self.waiters[recipient_id]['event'].set()

    def progress_targets(self, targets):
        # Reviewer notes are evidence, not a verdict. A review-only wait must
        # not turn unrelated mailbox traffic into paid review polling either.
        return {id_ for id_ in targets if self.c.agents[id_].role != 'verifier'}

    def visible(self, agent, artifact):
        if self.c.communication.config:
            return self.c.communication.record_visible(agent, artifact, artifact=True)
        return self.c.task.features.shared_workspace or artifact['author'] == agent.id

    def artifact_published(self, artifact):
        self.generation += 1
        self.publications[artifact['id']] = (self.generation, {'id': artifact['id'], 'author': artifact['author']})
        for id_, waiter in self.waiters.items():
            if artifact['author'] in self.progress_targets(waiter['targets']) and self.visible(self.c.agents[id_], artifact):
                waiter['event'].set()

    def ready(self, agent, targets):
        targets = self.progress_targets(targets)
        if targets and self.c.mailboxes.get(agent.id):
            return {'wake_reason': 'message_received'}
        refs = [ref for ref, (generation, artifact) in self.publications.items()
                if generation > self.observed.get(agent.id, 0) and artifact['author'] in targets
                and self.visible(agent, artifact)]
        if refs:
            return {'wake_reason': 'artifact_published', 'artifact_ids': refs}
        return None

    def closed_waits(self):
        # Wait is OR, not AND: an active external target can still unblock a
        # cycle-looking graph. Peel nodes that have a path to such progress.
        blocked = {id_ for id_, waiter in self.waiters.items()
                   if not self.ready(self.c.agents[id_], waiter['targets'])
                   and not any(self.c.runners[target].done() for target in waiter['targets'])}
        while True:
            removable = {id_ for id_ in blocked if not self.waiters[id_]['targets']
                         or any(target not in blocked for target in self.waiters[id_]['targets'])}
            if not removable:
                return blocked
            blocked -= removable

    async def wait(self, agent, ids):
        targets = {id_ for id_ in ids if not self.c.runners[id_].done()}
        ready = self.ready(agent, targets)
        if ready:
            return ready
        if not targets:
            await asyncio.sleep(0)
            return {'wake_reason': 'no_pending_agents'}
        waiter = {'targets': targets, 'event': asyncio.Event()}
        self.waiters[agent.id] = waiter
        notify = None
        try:
            if agent.id in self.closed_waits():
                names = self.c.agent_names()
                peers = ', '.join(names[id_] for id_ in ids if id_ in targets)
                self.c.emit('WAIT_CYCLE_PREVENTED', {'agent_ids': sorted(targets),
                    'reason': 'Closed wait dependency; no target can make progress'}, agent)
                raise PolicyDenied(f'{names[agent.id]} cannot wait for {peers}: this would leave agents waiting '
                                   'on one another. Read available findings, produce your own bounded contribution '
                                   'and complete_agent, or report a concrete blocker. Do not wait for the final synthesis as a worker.')
            self.c.emit('WAIT_STARTED', {'agent_ids': sorted(targets),
                'wait_kind': 'peer_progress' if self.progress_targets(targets) else 'verification_completion'}, agent)
            async with self.c.scheduler.suspended(agent):
                try:
                    # Registration, readiness check and event subscription occur
                    # without an intervening await, so arrivals cannot be lost.
                    notify = asyncio.create_task(waiter['event'].wait())
                    await asyncio.wait([self.c.runners[id_] for id_ in targets] + [notify],
                                       return_when=asyncio.FIRST_COMPLETED)
                    finished = sorted(id_ for id_ in targets if self.c.runners[id_].done())
                    ready = ({'wake_reason': 'verification_finished' if all(self.c.agents[id_].role == 'verifier' for id_ in finished)
                              else 'agent_finished', 'finished_agent_ids': finished} if finished else self.ready(agent, targets))
                finally:
                    self.waiters.pop(agent.id, None)
                    if notify is not None:
                        notify.cancel()
                        await asyncio.gather(notify, return_exceptions=True)
            self.c.emit('WAIT_RESUMED', {'agent_ids': sorted(targets), **ready}, agent)
            return ready
        finally:
            self.waiters.pop(agent.id, None)
