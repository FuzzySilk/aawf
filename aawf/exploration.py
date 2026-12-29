"""Fixed same-problem assignments and audited coverage, not a quality judge."""
from .organization import OrganizationV4
from .tools import PolicyDenied
from .diagnostics import CompletionDenied
from .investigations import InvestigationOutcomes


class SynthesisNotReady(PolicyDenied):
    def __init__(self, diagnosis):
        self.diagnosis = diagnosis
        super().__init__(diagnosis['instruction'])


class ExplorationPolicy:
    def __init__(self, controller):
        self.c = controller
        config = controller.task.organization
        self.config = config if isinstance(config, OrganizationV4) else None
        self.investigations = InvestigationOutcomes(controller)

    def assignment(self, index):
        return {'strategy': self.config.strategy, 'approach_index': index,
                'approach': self.config.approaches[index]}

    def context(self, agent):
        visible = {row['id'] for row in self.c._visible_agents(agent)} if agent.role != 'verifier' else set()
        names = self.c.agent_names()
        result = {'strategy': self.config.strategy,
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
        if self.c.exchange.accounted and agent.id == self.c.root_id:
            result['instruction'] = self.c.exchange.instruction(agent)
        if self.investigations.enabled:
            result['investigation_contract'] = self.investigations.context()
            result['instruction'] = ('Every worker investigates the full objective using its declared approach. '
                'Account for each investigation through the investigation_contract; not every worker must solve the problem. '
                'Partial, negative, inconclusive and blocked reports preserve work without approving claims or dropping requirements. '
                'Read peer content before citing it and attribute it using host author IDs. The lead must inspect every '
                'accounted report, explain what it adopted or rejected, and produce a separate final deliverable citing '
                'all reports in its evidence graph. Final checks and independent verification remain required as configured. '
                'A worker report is not a final deliverable. Do not spawn replacements in this fixed population.')
        return result

    def attempts(self):
        return [e['payload'] for e in self.c.store.events(self.c.id)
                if e['event_type'] == 'EXPLORATION_ATTEMPT_COMPLETED']

    def review_readiness(self, artifact_ids=()):
        """Lead-only host facts; prose titles/reviewer claims cannot create submissions."""
        workers = [a for a in self.c.agents.values() if a.role == 'worker']
        attempts = self.attempts()
        by_agent = {a['agent_id']: a for a in attempts}
        names = self.c.agent_names()
        exceptions = self.c.exchange.exceptions(artifact_ids)
        pending = [{'agent_id': a.id, 'display_name': names[a.id], 'status': a.status}
                   for a in workers if a.id not in exceptions and (a.id not in by_agent or a.status != 'completed')]
        seen, queue = set(), list(artifact_ids)
        while queue:
            ref = queue.pop()
            if ref not in seen:
                seen.add(ref)
                queue.extend(self.c._artifact(ref).get('evidence', []))
        required = [{'agent_id': a.id, 'display_name': names[a.id],
                     'artifact_ids': list(by_agent[a.id]['artifacts'])} for a in workers if a.id in by_agent]
        missing = [ref for row in required for ref in row['artifact_ids'] if ref not in seen]
        population_ready = len(workers) == self.config.workers
        stopped = any(row['status'] not in {'pending', 'running'} for row in pending)
        if not population_ready or stopped:
            category = 'workers_need_attention'
            instruction = 'Worker submissions are incomplete and waiting alone cannot resolve the current state. Inspect the roster and stop reasons; report a blocker or request host continuation. Do not spawn replacements or change limits.'
        elif pending:
            category = 'waiting_on_workers'
            instruction = 'Review is premature: wait for the unfinished workers to submit completed attempts, then inspect and synthesize their actual submissions.'
        elif missing:
            category = 'missing_submission_evidence'
            instruction = 'Publish a NEW synthesis citing every actual completed worker submission listed here, including rejected alternatives. Titles, findings and reviewer claims cannot substitute for those artifact IDs.'
        else:
            category = 'ready'
            instruction = 'Completed worker submissions are covered. This is provenance readiness only, not semantic approval or proof of useful peer influence.'
        return {'category': category, 'ready': category == 'ready', 'evaluated_artifact_ids': list(artifact_ids), 'pending_workers': pending,
                'required_submissions': required, 'missing_artifact_ids': missing,
                'instruction': instruction}

    def require_review_ready(self, agent, artifact_ids):
        if agent.id != self.c.root_id:
            return
        diagnosis = self.review_readiness(artifact_ids)
        if not diagnosis['ready']:
            self.c.emit('SYNTHESIS_NOT_READY', diagnosis, agent)
            raise SynthesisNotReady(diagnosis)

    def publication_inputs(self, agent, artifact_type):
        if self.config and agent.id == self.c.root_id and artifact_type in ('program', 'research_answer'):
            return list(dict.fromkeys(ref for attempt in self.attempts() for ref in attempt['artifacts']))
        return []

    def check_completion(self, agent, artifact_ids, unresolved):
        if not self.config:
            return
        if agent.role == 'worker':
            if not artifact_ids:
                raise CompletionDenied('completion_missing_artifacts',
                    'Publish your own result artifact and submit its returned ID. No artifact was submitted.', artifact_count=0)
            foreign = [ref for ref in artifact_ids if self.c._artifact(ref)['author'] != agent.id]
            if foreign:
                raise CompletionDenied('completion_wrong_owner',
                    'Submit your own result artifacts. Peer results may be evidence for your contribution, not substitutes for it.',
                    artifact_ids=foreign[:20], artifact_count=len(foreign))
            if unresolved:
                raise CompletionDenied('completion_unresolved_obligations',
                    'This completion still declares unresolved obligations. Final lead review is not a worker obligation. '
                    + ('Record investigation uncertainties in report limitations; account for the attempt with an honest outcome, '
                       'or report_blocker if work should remain unfinished.' if self.investigations.enabled else
                       'Finish your assigned contribution or report_blocker; do not simply erase genuine unresolved work.'),
                    unresolved_count=len(unresolved), artifact_ids=artifact_ids[:20])
            if self.investigations.enabled:
                self.investigations.submission(agent, artifact_ids)
        elif agent.id == self.c.root_id:
            workers = {a.id for a in self.c.agents.values() if a.role == 'worker'}
            attempts = self.attempts()
            exceptions = self.c.exchange.exceptions(artifact_ids)
            if len(workers) != self.config.workers or ({a['agent_id'] for a in attempts} | set(exceptions)) != workers:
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
            metadata = (self.investigations.metadata(self.investigations.submission(agent, artifact_ids))
                        if self.investigations.enabled else {})
            self.c.emit('EXPLORATION_ATTEMPT_COMPLETED', {
                'agent_id': agent.id, **agent.snapshot['exploration'], 'artifacts': artifact_ids, **metadata}, agent)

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
        self.investigations.restore_check()
