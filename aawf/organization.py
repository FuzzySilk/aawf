"""Versioned host-owned organization contract, separate from models/tools/budgets.

The schema can describe planned organizations. Execution currently accepts only
legacy-equivalent organizations; unsupported dimensions fail before work starts.
"""
from dataclasses import asdict, dataclass, fields


@dataclass(frozen=True)
class Organization:
    version: int = 1
    strategy: str = 'decomposition'
    population: str = 'adaptive'
    workers: int | None = None
    max_active_solvers: int | None = None
    communication: str = 'legacy'
    verification: str = 'required'

    def __post_init__(self):
        if type(self.version) is not int or self.version != 1:
            raise ValueError('Unsupported organization version; expected 1')
        choices = {
            'strategy': ('direct', 'decomposition', 'independent_attempts', 'collaborative_exploration'),
            'population': ('single', 'fixed', 'adaptive'),
            'communication': ('legacy', 'isolated', 'coordinator_mediated', 'direct_peer'),
            'verification': ('required', 'optional', 'disabled'),
        }
        for name, values in choices.items():
            if not isinstance(getattr(self, name), str) or getattr(self, name) not in values:
                raise ValueError('Unknown organization ' + name)
        if self.workers is not None and (type(self.workers) is not int or self.workers < 0):
            raise ValueError('Organization workers must be a nonnegative integer or null')
        if self.max_active_solvers is not None and (type(self.max_active_solvers) is not int or self.max_active_solvers < 1):
            raise ValueError('max_active_solvers must be a positive integer or null')
        if self.population == 'single' and (self.workers != 0 or self.strategy != 'direct'):
            raise ValueError('Single population requires zero workers and direct strategy')
        if self.population == 'fixed' and (self.workers is None or self.workers < 1):
            raise ValueError('Fixed population requires an explicit positive worker count')
        if self.population == 'adaptive' and self.workers is not None:
            raise ValueError('Adaptive population requires workers=null; lifetime capacity is a budget')
        if self.strategy == 'direct' and self.population != 'single':
            raise ValueError('Direct strategy requires a single population')

    @classmethod
    def from_dict(cls, value):
        # JSON requires every field: omission is not permission to choose policy.
        expected = {f.name for f in fields(cls)}
        if not isinstance(value, dict) or set(value) != expected:
            raise ValueError('Organization requires exactly: ' + ', '.join(sorted(expected)))
        return cls(**value)

    def runtime_limitations(self):
        reasons = []
        if self.strategy not in ('direct', 'decomposition'):
            reasons.append('Independent/collaborative same-problem execution is not implemented yet (C3)')
        if self.max_active_solvers is not None:
            reasons.append('A separate solver concurrency limit is not implemented yet (C2)')
        if self.communication != 'legacy':
            reasons.append('Cross-channel communication topology enforcement is not implemented yet (C4); use legacy')
        if self.population == 'single' and self.verification != 'disabled':
            reasons.append('Legacy single mode cannot create independent verifiers')
        return reasons


def legacy_organization(task):
    """Describe legacy choices without changing or backfilling saved tasks."""
    mode = task.features.mode
    return Organization(strategy='direct' if mode == 'single' else 'decomposition',
        population=mode, workers=0 if mode == 'single' else len(task.fixed_subtasks) if mode == 'fixed' else None,
        verification='required' if task.require_verification else
                     'optional' if task.features.verification and mode != 'single' else 'disabled')


def validate_execution(task):
    organization = task.organization
    if organization is None:
        return  # Preserve legacy validation/behavior, including historical runs.
    if not isinstance(organization, Organization):
        raise ValueError('Use Organization.from_dict for serialized organization settings')
    reasons = organization.runtime_limitations()
    if reasons:
        raise ValueError('Organization cannot execute: ' + '; '.join(reasons))
    expected = legacy_organization(task)
    different = [f.name for f in fields(organization) if getattr(organization, f.name) != getattr(expected, f.name)]
    if different:
        raise ValueError('Organization conflicts with legacy task settings: ' + ', '.join(different))
    minimum = 1 + (organization.workers or 0) + int(organization.verification == 'required')
    if minimum > task.budget.max_agents:
        raise ValueError('Organization needs lifetime slots for the lead, every fixed worker and a required verifier')
    if minimum > 1 and task.budget.max_agent_depth < 1:
        raise ValueError('Organization requires agent depth of at least one')


def describe(organization):
    """Inspect a declaration without suggesting that planned settings can execute."""
    reasons = organization.runtime_limitations()
    return {'organization': asdict(organization), 'runtime_dimensions_supported': not reasons,
            'limitations': reasons,
            'note': 'Schema validation only. Task features, fixed assignments and lifetime budgets are checked at execution admission. '
                    'Workers exclude the lead and verifiers. Solver concurrency includes lead/workers/synthesizers, not verifiers. '
                    'Null concurrency retains legacy scheduling within hard budgets. Legacy communication retains existing per-channel rules; '
                    'it does not claim isolated or direct-peer swarm enforcement.'}
