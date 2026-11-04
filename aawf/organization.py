"""Versioned host-owned organization contract, separate from models/tools/budgets.

V1 retains legacy-equivalent admission. V2 adds role pools and solver concurrency;
unsupported strategy/topology dimensions fail before work starts.
"""
from dataclasses import asdict, dataclass, fields
from typing import ClassVar


@dataclass(frozen=True)
class Organization:
    SCHEMA_VERSION: ClassVar[int] = 1
    version: int = 1
    strategy: str = 'decomposition'
    population: str = 'adaptive'
    workers: int | None = None
    max_active_solvers: int | None = None
    communication: str = 'legacy'
    verification: str = 'required'

    def __post_init__(self):
        if type(self.version) is not int or self.version != self.SCHEMA_VERSION:
            raise ValueError('Unsupported organization version for this contract')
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
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 2:
            return OrganizationV2.from_dict(value)
        # JSON requires every field: omission is not permission to choose policy.
        expected = {f.name for f in fields(cls)}
        if not isinstance(value, dict) or set(value) != expected:
            raise ValueError('Organization requires exactly: ' + ', '.join(sorted(expected)))
        return cls(**value)

    def runtime_limitations(self):
        reasons = []
        if self.strategy not in ('direct', 'decomposition'):
            reasons.append('Independent/collaborative same-problem execution is not implemented yet (C3)')
        if self.version == 1 and self.max_active_solvers is not None:
            reasons.append('Version 1 preserves legacy concurrency; use OrganizationV2 for an enforced solver limit')
        if self.communication != 'legacy':
            reasons.append('Cross-channel communication topology enforcement is not implemented yet (C4); use legacy')
        if self.population == 'single' and self.verification != 'disabled':
            reasons.append('Legacy single mode cannot create independent verifiers')
        return reasons


@dataclass(frozen=True)
class OrganizationV2(Organization):
    """Lifetime role pools and an optional solver-turn concurrency limit."""
    SCHEMA_VERSION: ClassVar[int] = 2
    version: int = 2
    coordinator_slots: int = 1
    worker_slots: int = 2
    verifier_slots: int = 2

    def __post_init__(self):
        super().__post_init__()
        for name in ('coordinator_slots', 'worker_slots', 'verifier_slots'):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(name + ' must be a nonnegative integer')
        if self.coordinator_slots != 1:
            raise ValueError('Exactly one lead/coordinator slot is currently supported')
        if self.population == 'single' and self.worker_slots != 0:
            raise ValueError('Single population requires worker_slots=0')
        if self.population == 'fixed' and self.worker_slots != self.workers:
            raise ValueError('Fixed worker_slots must equal the requested worker population')
        if self.verification == 'disabled' and self.verifier_slots != 0:
            raise ValueError('Disabled verification requires verifier_slots=0')
        if self.verification != 'disabled' and self.verifier_slots < 1:
            raise ValueError('Enabled verification requires at least one verifier slot')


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
    different = [name for name in ('strategy', 'population', 'workers', 'communication', 'verification')
                 if getattr(organization, name) != getattr(expected, name)]
    if different:
        raise ValueError('Organization conflicts with legacy task settings: ' + ', '.join(different))
    minimum = 1 + (organization.workers or 0) + int(organization.verification == 'required')
    if isinstance(organization, OrganizationV2):
        minimum = organization.coordinator_slots + organization.worker_slots + organization.verifier_slots
    if minimum > task.budget.max_agents:
        raise ValueError('Organization needs enough lifetime budget slots for its lead, workers and verifiers')
    if minimum > 1 and task.budget.max_agent_depth < 1:
        raise ValueError('Organization requires agent depth of at least one')


def describe(organization):
    """Inspect a declaration without suggesting that planned settings can execute."""
    reasons = organization.runtime_limitations()
    return {'organization': asdict(organization), 'runtime_dimensions_supported': not reasons,
            'limitations': reasons,
            'note': 'Schema validation only. Task features, fixed assignments and lifetime budgets are checked at execution admission. '
                    'Workers exclude the lead and verifiers. Solver concurrency includes lead/workers/synthesizers, not verifiers. '
                    'V2 role pools are lifetime limits reserved within the global agent budget; V1 does not add role pools. '
                    'Null concurrency retains legacy scheduling within hard budgets. Legacy communication retains existing per-channel rules; '
                    'it does not claim isolated or direct-peer swarm enforcement.'}
