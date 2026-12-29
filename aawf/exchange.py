"""Optional fixed-team exchange policies. All transitions run on the controller loop."""
import asyncio

from . import peer_messages
from .runtime_rules import TERMINAL
from .store import canonical
from .tools import PolicyDenied


class Exchange:
    def __init__(self, controller):
        self.c = controller
        self.mode = controller.task.context.get('swarm_exchange', 'standard')
        self.changed = asyncio.Event()

    def workers(self):
        return [w for w in self.c.agents.values() if w.fixed_worker_number]

    def ready(self):
        return all(w.exchange_draft for w in self.workers())

    def available(self, sender, worker):
        c = self.c
        return (self.mode == 'autonomous' and worker.fixed_worker_number is not None
                and worker.status == 'completed' and worker.standby_count < 2
                and worker.turns_used < c.task.budget.max_steps_per_agent
                and sender.role in ('worker', 'lead') and sender.status not in TERMINAL
                and not sender.standby_from and not c._halt.is_set() and not c.final
                and not any(a.role == 'verifier' for a in c.agents.values()))

    def wake(self, worker, record):
        c = self.c
        worker.standby_summary = worker.summary
        worker.standby_from = record['from']
        worker.standby_count += 1
        worker.status = 'pending'
        c._save_agent(worker, 'STANDBY_REQUESTED')
        c.runners[worker.id] = asyncio.create_task(c._run_agent(worker))

    def finish_reply(self, worker, sent):
        # Preserve the original submission, including any investigation accounting.
        worker.summary = worker.standby_summary
        worker.standby_summary = ''
        worker.standby_from = ''
        worker.status = 'completed'
        self.c._save_agent(worker, 'STANDBY_ANSWERED' if sent else 'STANDBY_UNANSWERED')

    def instruction(self, agent):
        if agent.standby_from:
            return ('One standby response only. Use message_agent to reply directly to '
                    + agent.standby_from + '. You can omit agent_id for this reply. Your original submission remains final.')
        if self.mode == 'scheduled':
            return ('Each worker publishes a first finding with publish_artifact. The host shares it and '
                    'its assigned source with the lead and peers and waits for all first findings. '
                    'Review incoming findings and revise if needed before completing.')
        return ('Choose whether and when to communicate. Direct message_agent can reach completed workers '
                'marked standby for a single reply per request before review. Broadcast reaches active '
                'teammates only. Check incoming messages before finishing.')

    def check_blocker(self, agent, context):
        # The lead may have been reasoning over an obsolete roster. Give it
        # one opportunity to reassess, retaining its right to stop.
        c = self.c
        if (self.mode != 'autonomous' or agent.id != c.root_id or agent.blocker_refreshed
                or agent.turns_used >= c.task.budget.max_steps_per_agent):
            return
        completed = [row['id'] for row in context['agents']
                     if row['role'] == 'worker' and row['status'] != 'completed'
                     and c.agents[row['id']].status == 'completed']
        if completed or c.mailboxes[agent.id]:
            agent.blocker_refreshed = True
            c._save_agent(agent, 'BLOCKER_REFRESHED')
            raise PolicyDenied('Team status or mail changed during this decision. Review the updated '
                               'roster and inbox. Report the blocker again if it still applies.')

    def check(self, agent, action, args):
        if agent.standby_from:
            if action == 'message_agent' and 'agent_id' not in args:
                args['agent_id'] = agent.standby_from
            if action != 'message_agent' or args.get('agent_id') != agent.standby_from:
                raise PolicyDenied(self.instruction(agent))
        if not agent.fixed_worker_number or self.mode == 'standard':
            return
        if self.mode == 'scheduled' and not self.ready() and action in ('wait', 'complete_agent'):
            raise PolicyDenied('Publish your initial finding before waiting or completing the exchange')
        if action == 'complete_agent' and self.c.mailboxes[agent.id]:
            self.c.emit('FINAL_MAIL_PENDING', {'count': len(self.c.mailboxes[agent.id])}, agent)
            raise PolicyDenied('New mail arrived during this turn. Review it before completing.')

    def published(self, agent, artifact):
        if self.mode != 'scheduled' or not agent.fixed_worker_number or agent.exchange_draft:
            return
        c = self.c
        workers = self.workers()
        if all(w.exchange_draft or w == agent for w in workers):
            # Admit the whole round before delivering any part of it.
            batch = []
            for w in workers:
                draft = artifact if w == agent else c._artifact(w.exchange_draft)
                source = peer_messages.packet(c, w)
                body = draft['content']
                if not isinstance(body, str):
                    body = canonical(body)
                for dest in [c.agents[c.root_id], *workers]:
                    if dest != w:
                        batch.append((w, peer_messages.prepare(c, w, dest.id,
                            '[Scheduled finding] ' + body[:1900], artifact_refs=[draft['id']],
                            evidence_refs=[source['id']] if source else [])))
            c.communication.admit_messages([record for _, record in batch])
            for sender, record in batch:
                peer_messages.deliver(c, sender, record)
            c.emit('SCHEDULED_EXCHANGE', {'deliveries': len(batch)}, agent)
        agent.exchange_draft = artifact['id']
        c._save_agent(agent, 'EXCHANGE_DRAFT_READY')
        self.changed.set()

    async def before_turn(self, agent):
        if self.mode != 'scheduled' or not agent.exchange_draft:
            return
        while not self.ready():
            if any(w.status in TERMINAL and not w.exchange_draft for w in self.workers()):
                agent.status = 'blocked'
                agent.summary = 'A worker stopped before sharing its first finding.'
                self.c._save_agent(agent, 'EXCHANGE_BLOCKED')
                return
            self.changed.clear()
            await self.changed.wait()
