"""Fixed same-problem assignments and audited coverage, not a quality judge."""
from .organization import OrganizationV4
from .tools import PolicyDenied


class ExplorationPolicy:
    def __init__(self, controller):
        self.c = controller
        config = controller.task.organization
        self.config = config if isinstance(config, OrganizationV4) else None

    def assignment(self, index):
        return {'strategy': self.config.strategy, 'approach_index': index,
                'approach': self.config.approaches[index]}

    def context(self, agent):
        visible = {row['id'] for row in self.c._visible_agents(agent)} if agent.role != 'verifier' else set()
        names = self.c.agent_names()
        return {'strategy': self.config.strategy,
                'assignment': agent.snapshot.get('exploration') if agent.role == 'worker' else None,
                'visible_assignments': [{'agent_id': a.id, 'display_name': names[a.id], **a.snapshot['exploration']}
                    for a in self.c.agents.values() if a.id in visible and 'exploration' in a.snapshot],
                'submitted_attempts': [{**a, 'display_name': names.get(a['agent_id'], a['agent_id'])} for a in self.attempts()] if agent.id == self.c.root_id else [],
                'instruction': 'The host intentionally assigned the full problem to every worker. Overlap is authorized '
                    'for this fixed population, not an invitation to spawn replacements or bypass file ownership. '
                    'Workers: follow your declared approach, investigate the full objective, publish your result and '
                    'complete_agent with at least one of your own artifact IDs. Report limits or counterexamples honestly. '
                    'A critique is useful evidence but is not a finished candidate when the task also asks for a proposed solution. '
                    'Read peer artifact content before citing it; explain what you accepted, rejected or left unchanged, '
                    'without inventing a benefit. Use artifact_index.author and author_display_name for attribution; '
                    'do not describe self-authored artifacts as another agent\'s findings. Titles are descriptions, not proof of authorship. '
                    'Lead: wait for all attempts, inspect their artifacts, compare alternatives and explain the selected '
                    'or combined answer. Cite every submitted attempt artifact in the final artifacts evidence graph, '
                    'including rejected alternatives. Then obtain independent final verification as configured. '
                    'Typed program/research publications attach submitted attempt references automatically as provenance; '
                    'you must still inspect and compare them, and explain the decision in the deliverable. '
                    'Declared approaches and evidence references do not prove diverse reasoning or a correct synthesis.'}

    def attempts(self):
        return [e['payload'] for e in self.c.store.events(self.c.id)
                if e['event_type'] == 'EXPLORATION_ATTEMPT_COMPLETED']

    def publication_inputs(self, agent, artifact_type):
        if self.config and agent.id == self.c.root_id and artifact_type in ('program', 'research_answer'):
            return list(dict.fromkeys(ref for attempt in self.attempts() for ref in attempt['artifacts']))
        return []

    def check_completion(self, agent, artifact_ids, unresolved):
        if not self.config:
            return
        if agent.role == 'worker':
            if unresolved or not artifact_ids or any(self.c._artifact(ref)['author'] != agent.id for ref in artifact_ids):
                raise PolicyDenied('Exploration workers must submit their own result artifacts without unresolved blockers; publish a bounded finding or report_blocker')
        elif agent.id == self.c.root_id:
            workers = {a.id for a in self.c.agents.values() if a.role == 'worker'}
            attempts = self.attempts()
            if len(workers) != self.config.workers or {a['agent_id'] for a in attempts} != workers:
                raise PolicyDenied('Every exploration worker must submit a completed attempt before final synthesis')
            seen, pending = set(), list(artifact_ids)
            while pending:
                ref = pending.pop()
                if ref not in seen:
                    seen.add(ref)
                    pending.extend(self.c._artifact(ref).get('evidence', []))
            if any(not set(a['artifacts']).issubset(seen) for a in attempts):
                raise PolicyDenied('Final evidence must account for every submitted exploration artifact, including rejected alternatives')

    def completed(self, agent, artifact_ids):
        if self.config and agent.role == 'worker':
            self.c.emit('EXPLORATION_ATTEMPT_COMPLETED', {
                'agent_id': agent.id, **agent.snapshot['exploration'], 'artifacts': artifact_ids}, agent)

    def restore_check(self):
        if not self.config:
            return
        workers = [a for a in self.c.agents.values() if a.role == 'worker']
        indices = []
        for agent in workers:
            assignment = agent.snapshot.get('exploration', {})
            index = assignment.get('approach_index')
            if (type(index) is not int or not 0 <= index < self.config.workers
                    or assignment != self.assignment(index) or agent.objective != self.c.task.objective):
                raise ValueError('Saved exploration assignment conflicts with its immutable strategy')
            indices.append(index)
        if sorted(indices) != list(range(self.config.workers)):
            raise ValueError('Saved exploration population is incomplete or duplicated')
