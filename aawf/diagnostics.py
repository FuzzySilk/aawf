"""Cheap host diagnoses of denied actions; never automatic retries or authority."""
from collections import Counter
from .tools import PolicyDenied


class CompletionDenied(PolicyDenied):
    """Bounded host facts, never raw completion prose or arbitrary arguments."""
    def __init__(self, category, instruction, **facts):
        self.diagnosis = {'category': category, 'instruction': instruction, **facts}
        super().__init__(instruction)


def diagnose_block(controller, agent, action, arguments, error):
    from .exploration import SynthesisNotReady
    if isinstance(error, (SynthesisNotReady, CompletionDenied)):
        return error.diagnosis
    if action == 'call_tool' and arguments.get('name') not in agent.tools:
        return {'category': 'unavailable_tool',
                'instruction': 'This is a capability restriction, not a timing delay. Choose from your advertised tools/actions; waiting will not grant this tool.'}
    if action == 'spawn_agent' and (controller.task.features.mode != 'adaptive' or agent.role == 'verifier'):
        return {'category': 'fixed_population_or_role',
                'instruction': 'This mode/role cannot spawn agents. Use the existing assigned team; waiting will not enable spawning.'}
    return {'category': 'policy_or_readiness',
            'instruction': 'Inspect the action error and current host state. This denial alone does not establish a timing fault. Do not retry unchanged or alter permissions/budgets.'}


def report_diagnostics(events):
    """Historical counts, not inferred live liveness or a model verdict."""
    categories = Counter(e['payload'].get('diagnosis', {}).get('category') for e in events
                         if e['event_type'] == 'POLICY_BLOCKED' and e['payload'].get('diagnosis'))
    budget = sum(e['event_type'] == 'MODEL_BUDGET_BLOCKED' for e in events)
    cycles = sum(e['event_type'] == 'WAIT_CYCLE_PREVENTED' for e in events)
    if not categories and not budget and not cycles:
        return []
    rows = ['## Coordination diagnostics',
            'Recorded history, not a claim that a delay is a deadlock. Read current agent status before acting. These checks do not restart agents, raise budgets or grant permissions.']
    labels = {'waiting_on_workers': 'Premature review: workers still running',
              'workers_need_attention': 'Incomplete workers needing attention',
              'missing_submission_evidence': 'Missing completed worker references',
              'unavailable_tool': 'Unavailable tool requests',
              'fixed_population_or_role': 'Spawning unavailable in mode/role',
              'policy_or_readiness': 'Other policy/readiness denials'}
    labels.update({
        'completion_missing_artifacts': 'Completion missing submitted artifacts',
        'completion_unknown_artifact': 'Completion references unavailable artifacts',
        'completion_wrong_owner': 'Completion references another agent\'s artifacts',
        'completion_unresolved_obligations': 'Completion has unresolved obligations',
        'investigation_report_required': 'Investigation report missing or ambiguous',
        'investigation_report_invalid': 'Investigation report does not meet its contract',
        'candidate_missing': 'Candidate required for this submission',
        'candidate_wrong_type_or_owner': 'Candidate type or ownership mismatch',
        'candidate_checks_failed': 'Candidate failed deterministic checks',
        'correction_plan_required': 'Correction needs a recorded plan',
        'correction_plan_invalid': 'Invalid correction plan',
        'correction_stale': 'Correction references a superseded check',
        'correction_unchanged': 'Correction repeats failed content',
        'correction_plan_used': 'Correction plan already consumed',
        'correction_limit_reached': 'Cumulative correction allowance exhausted',
        'lead_recovery_denied': 'Lead recovery decision or follow-up denied',
    })
    rows.extend(f'- {labels.get(category, category)}: {count}' for category,count in categories.items())
    if budget:
        rows.append(f'- Model calls paused by token/cost admission: {budget}. Waiting alone does not increase limits; inspect reservation diagnostics before host continuation.')
    if cycles:
        rows.append(f'- Closed wait cycles prevented: {cycles}. Inspect dependency targets; a normal wait is not itself a cycle.')
    return rows
