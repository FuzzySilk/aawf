"""Host-assembled program metadata; agents still choose publication and completion."""
from .tools import PolicyDenied
from .dependencies import execution_matches


PROGRAM_ACTIONS = {
    'publish_program': {'title': 300, 'summary': 8000},
    'complete_program': {'artifact_id': 200, 'summary': 8000},
}


def validate_program_action(action, args):
    fields = PROGRAM_ACTIONS[action]
    if not isinstance(args, dict) or set(args) != set(fields):
        raise ValueError('program_action_fields')
    if any(not isinstance(args[k], str) or not args[k].strip() or len(args[k]) > limit
           for k, limit in fields.items()):
        raise ValueError('program_action_text')


def program_schema(action, context):
    properties = {k: {'type': 'string', 'minLength': 1, 'maxLength': limit}
                  for k, limit in PROGRAM_ACTIONS[action].items()}
    if action == 'complete_program':
        delivery = context.get('host_workflow', {}).get('delivery', {})
        eligible = delivery.get('eligible_artifact_ids', [])
        if eligible:
            properties['artifact_id']['enum'] = eligible
        if len(eligible) == 1:
            exact = next((r.get('reviewed_summary') for r in delivery.get('candidates', [])
                          if r['artifact_id'] == eligible[0]), None)
            if exact:
                properties['summary']['enum'] = [exact]
    return {'type': 'object', 'properties': properties,
            'required': list(properties), 'additionalProperties': False}


class ProgramDelivery:
    def __init__(self, workflow):
        self.program = workflow
        self.c = workflow.controller

    def require_lead(self, agent):
        if agent.id != self.c.root_id or agent.role != 'lead':
            raise PolicyDenied('Only the program lead can publish or complete the integrated program')

    def publish(self, agent, title, summary):
        self.require_lead(agent)
        validate_program_action('publish_program', {'title': title, 'summary': summary})
        from .runtime import TERMINAL
        if any(a.id != agent.id and a.status not in TERMINAL for a in self.c.agents.values()):
            raise PolicyDenied('Wait for active agents before publishing the integrated program')
        files, digest, _ = self.program.state()
        content = {'source_snapshot_sha256': digest, 'filenames': list(files), 'summary': summary}
        if self.c.task.context.get('execution_environment'):
            content['execution_environment'] = self.c.task.context['execution_environment']
        check = self.program.prerequisites([{'content': content}])
        if check is not True:
            raise PolicyDenied(check)
        # These references come from audited host execution, never model-supplied IDs.
        executions = [e for e in self.c.store.events(self.c.id)
                      if e['event_type'] == 'TOOL_COMPLETED' and e['payload'].get('tool') == 'run_tests'
                      and e['payload'].get('result', {}).get('snapshot_sha256') == digest
                      and execution_matches(self.c.task, e['payload'].get('result', {}))
                      and e['payload']['result'].get('test_selection') == {'start_directory': '.', 'pattern': 'test*.py'}
                      and e['agent_id'] in self.c.agents and self.c.agents[e['agent_id']].role != 'verifier']
        if not executions or executions[-1]['payload']['result'].get('success') is not True:
            raise PolicyDenied('Run the full producer test suite successfully on the current source before publishing')
        event = executions[-1]
        content.update(host_assembled=True, test_execution={
            'tool_event_id': event['event_id'], 'agent_id': event['agent_id'],
            'success': True, 'test_selection': {'start_directory': '.', 'pattern': 'test*.py'}})
        inputs = self.c.exploration.publication_inputs(agent, 'program')
        # Identical repeated requests return the existing immutable artifact. This
        # also survives continuation; a new result cannot inherit another ID's review.
        for artifact in reversed(self.c.store.records(self.c.id, 'artifact')):
            if (artifact['author'] == agent.id and artifact['type'] == 'program'
                    and artifact['title'] == title and artifact['content'] == content
                    and artifact.get('exploration_inputs', []) == inputs):
                return {**artifact, 'reused': True}
        return {**self.c._publish(agent, 'program', title, content), 'reused': False}

    async def complete(self, agent, artifact_id, summary):
        self.require_lead(agent)
        validate_program_action('complete_program', {'artifact_id': artifact_id, 'summary': summary})
        artifact = self.c._artifact(artifact_id)
        if artifact['author'] != agent.id:
            raise PolicyDenied('Select your own integrated program artifact from host_workflow.delivery')
        # Exactly the existing completion path: no default ID, no inferred review,
        # no auto-publication, and no shortcut around host acceptance.
        return await self.c._complete(agent, summary, [artifact_id])

    def context(self, agent):
        if agent.id != self.c.root_id or agent.role != 'lead':
            return {}
        _, digest, _ = self.program.state()
        candidates = []
        for artifact in self.c.store.records(self.c.id, 'artifact'):
            content = artifact['content']
            if (artifact['author'] != agent.id or not isinstance(content, dict)
                    or 'source_snapshot_sha256' not in content or 'filenames' not in content):
                continue
            if content['source_snapshot_sha256'] != digest:
                continue  # Old source is never an eligible candidate.
            blockers = []
            try:
                self.c._completion_preflight(agent, [artifact['id']], [])
            except PolicyDenied as exc:
                blockers.append(str(exc))
            check = self.program.acceptance(self.c.task, [artifact])
            if check is not True:
                blockers.append(check)
            host_check = self.program.host_acceptance.context()
            if host_check['status'] == 'failed':
                blockers.append('Configured host acceptance failed: ' + host_check['diagnostic'])
            candidates.append({'artifact_id': artifact['id'], 'title': artifact['title'],
                               'review_status': self.c._review_status(artifact['id'])['status'],
                               'eligible': not blockers, 'blockers': blockers})
            if self.c.task.context.get('reviewed_program_summary') and not blockers:
                candidates[-1]['reviewed_summary'] = content.get('summary')
        return {'source_snapshot_sha256': digest, 'candidates': candidates,
                'eligible_artifact_ids': [r['artifact_id'] for r in candidates if r['eligible']],
                'note': 'Current-source candidates only. Eligibility is mechanical, not proof of correctness. '
                        + ('Use the selected candidate’s exact reviewed_summary. ' if
                           self.c.task.context.get('reviewed_program_summary') else 'Choose the artifact and summary yourself; ')
                        + 'completion rechecks all host gates and runs any pending configured host acceptance. '
                        'Publish with publish_program(title, summary); never reconstruct hashes or filenames.'}
