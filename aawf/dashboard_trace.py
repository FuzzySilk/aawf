"""Read-only projection for dashboard polling against an append-only task trace."""
from collections import deque
import json

from .agent_timing import AgentTiming
from .identity import agent_names


class DashboardTrace:
    def __init__(self, full_events=False):
        self.tail = deque(maxlen=None if full_events else 200)
        self.latest = {}
        self.record_seq = self.event_seq = self.count = 0
        self.tokens = self.cost = self.uncertain = self.tools = 0
        self.reservations = {}
        self.started = self.resumed = None
        self.timing = AgentTiming({})

    def read(self, db, task_id):
        for seq, kind, key, body in db.execute(
                'SELECT seq,kind,id,body FROM records WHERE task_id=? AND seq>? ORDER BY seq',
                (task_id, self.record_seq)):
            self.latest[kind, key] = json.loads(body)
            self.record_seq = seq
        names = agent_names([row for (kind, _), row in self.latest.items() if kind == 'agent'])
        if names != self.timing.names:
            self.timing = AgentTiming(names)
            # Old waits can reference agents whose display names became known later.
            if self.event_seq:
                for body, in db.execute('SELECT body FROM events WHERE task_id=? AND seq<=? ORDER BY seq',
                                        (task_id, self.event_seq)):
                    self.timing.observe(json.loads(body))
        for seq, body in db.execute('SELECT seq,body FROM events WHERE task_id=? AND seq>? ORDER BY seq',
                                    (task_id, self.event_seq)):
            event = json.loads(body)
            self.timing.observe(event)
            self.tail.append((seq, event))
            self.event_seq = seq
            self.count += 1
            kind, payload, actor = event['event_type'], event['payload'], event['agent_id']
            if kind == 'MODEL_REQUESTED':
                self.reservations[actor] = {'request_event_id': event['event_id'], 'started': event['timestamp'],
                                            'reserved_tokens': payload['reserved_tokens'], 'reserved_cost': payload['reserved_cost']}
            elif kind in {'MODEL_COMPLETED', 'MODEL_FAILED'}:
                self.reservations.pop(actor, None)
                self.tokens += event['token_cost']
                self.cost += payload.get('cost', 0) if kind == 'MODEL_COMPLETED' else event['tool_cost']
                self.uncertain += int(payload.get('usage_uncertain', False))
            elif kind == 'TOOL_CALLED':
                self.cost += event['tool_cost']
                self.tools += 1
            elif kind == 'TASK_STARTED' and self.started is None:
                self.started = event
            elif kind == 'TASK_RESUMED':
                self.resumed = event
