"""Host-owned convenience settings; resolved organization remains authoritative."""
from dataclasses import asdict

from .organization import OrganizationV2, OrganizationV3, OrganizationV4, OrganizationV5, OrganizationV6, OrganizationV7, OrganizationV8, OrganizationV9

NAMES = ('solo', 'coordinated_team', 'collaborative_swarm', 'controlled_experiment')
LABELS = dict(zip(NAMES, ('Solo', 'Coordinated Team', 'Collaborative Swarm', 'Controlled Experiment')))


def expand_request(data):
    """Return a copy; never rewrite explicit contradictory legacy settings."""
    data = dict(data)
    name = data.get('preset')
    settings = data.get('team', {})
    if not isinstance(settings, dict):
        raise ValueError('Team settings must be an object')
    if name is None:
        if settings:
            raise ValueError('Team settings require an explicit preset')
        return data
    if not isinstance(name, str) or name not in NAMES:
        raise ValueError('Unknown team preset')
    if data.get('organization') is not None:
        raise ValueError('Choose a preset or an organization declaration, not both')
    allowed = set() if name == 'solo' else {'max_active_solvers', 'verifier_slots'}
    if name in ('collaborative_swarm', 'controlled_experiment'):
        allowed.add('approaches')
        allowed.add('final_review_slots')
        allowed.add('investigation_outcomes')
        allowed.add('work_ledger')
        allowed.add('lead_recovery')
        allowed.add('simple_recovery')
    if name == 'controlled_experiment':
        allowed.update(('strategy', 'communication'))
    if set(settings) - allowed:
        raise ValueError('Settings do not apply to this preset: ' + ', '.join(sorted(set(settings) - allowed)))
    if 'investigation_outcomes' in settings and type(settings['investigation_outcomes']) is not bool:
        raise ValueError('investigation_outcomes must be enabled or disabled')
    if 'work_ledger' in settings and type(settings['work_ledger']) is not bool:
        raise ValueError('work_ledger must be enabled or disabled')
    if 'lead_recovery' in settings and type(settings['lead_recovery']) is not bool:
        raise ValueError('lead_recovery must be enabled or disabled')
    if 'simple_recovery' in settings and type(settings['simple_recovery']) is not bool:
        raise ValueError('simple_recovery must be enabled or disabled')
    if settings.get('simple_recovery') and any(settings.get(key) is False for key in ('lead_recovery', 'work_ledger', 'investigation_outcomes')):
        raise ValueError('Simple recovery includes lead recovery, work ledger and investigation outcomes')
    if settings.get('lead_recovery') and any(settings.get(key) is False for key in ('work_ledger', 'investigation_outcomes')):
        raise ValueError('Lead recovery includes work ledger and investigation outcomes; do not explicitly disable them')
    if settings.get('work_ledger') and settings.get('investigation_outcomes') is False:
        raise ValueError('Work ledger includes investigation outcomes; do not explicitly disable them')
    mode = 'single' if name == 'solo' else 'fixed'
    if 'mode' in data and data['mode'] != mode:
        raise ValueError('Execution mode conflicts with the selected preset')
    subtasks = data.get('fixed_subtasks', [])
    if not isinstance(subtasks, (list, tuple)):
        raise ValueError('Worker assignments must be a list')
    if name == 'solo':
        if subtasks:
            raise ValueError('Solo does not create workers')
        org = OrganizationV2(strategy='direct', population='single', workers=0, worker_slots=0,
                             verifier_slots=0, verification='disabled', max_active_solvers=1)
    else:
        strategy = settings.get('strategy', 'independent_attempts' if name == 'controlled_experiment' else
                                'collaborative_exploration' if name == 'collaborative_swarm' else 'decomposition')
        common = {'population': 'fixed', 'max_active_solvers': settings.get('max_active_solvers', 2),
                  'verifier_slots': settings.get('verifier_slots', 2)}
        if common['max_active_solvers'] is None:
            raise ValueError('Presets require an explicit positive solver concurrency limit')
        if strategy == 'decomposition':
            if settings.get('investigation_outcomes') or settings.get('work_ledger') or settings.get('lead_recovery') or settings.get('simple_recovery'):
                raise ValueError('Investigation outcomes require same-problem exploration')
            if 'final_review_slots' in settings:
                raise ValueError('Final-review reserve currently requires same-problem exploration')
            if settings.get('approaches'):
                raise ValueError('Decomposition uses worker assignments, not exploration approaches')
            if not subtasks or any(not isinstance(s, str) or not s.strip() or len(s) > 8000 for s in subtasks):
                raise ValueError('Provide nonempty worker assignments for the coordinated/decomposition team')
            common.update(workers=len(subtasks), worker_slots=len(subtasks))
            org = (OrganizationV2(**common) if name == 'coordinated_team' else
                   OrganizationV3(**common, communication=settings.get('communication', 'isolated')))
        else:
            if subtasks:
                raise ValueError('Same-problem exploration uses approaches, not worker assignments')
            approaches = settings.get('approaches', OrganizationV4().approaches)
            if not isinstance(approaches, (list, tuple)):
                raise ValueError('Approaches must be a list')
            version = OrganizationV5 if 'final_review_slots' in settings else OrganizationV4
            if settings.get('investigation_outcomes'):
                version = OrganizationV6
            if settings.get('work_ledger'):
                version = OrganizationV7
            if settings.get('lead_recovery'):
                version = OrganizationV8
            if settings.get('simple_recovery'):
                version = OrganizationV9
            if 'final_review_slots' in settings:
                common['final_review_slots'] = settings['final_review_slots']
            org = version(**common, workers=len(approaches), worker_slots=len(approaches),
                approaches=approaches, strategy=strategy,
                communication=settings.get('communication', 'isolated' if strategy == 'independent_attempts' else 'direct_peer'))
    data.update(mode=mode, organization=asdict(org))
    return data


def validate_artifact_only(context):
    value = context.get('artifact_only', False)
    if type(value) is not bool:
        raise ValueError('Artifacts-only execution must be enabled or disabled')
    if value and any(context.get(key) for key in ('python_sandbox', 'web_research', 'research_contract',
                                                 'project_input', 'required_files', 'fixed_file_assignments')):
        raise ValueError('Artifacts-only execution cannot use file assignments, project imports, Python or web research')
