"""Versioned host-owned organization contract, separate from models/tools/budgets.

V1 retains legacy-equivalent admission. V2 adds role pools and solver concurrency;
V3 adds explicit communication policies; V4 adds fixed same-problem exploration.
V5 optionally protects lifetime slots for independent review of final synthesis.
V6 adds accounted investigation outcomes for opt-in artifact-only exploration.
V7 adds durable host-owned work cards without additional agent authority.
V8 adds bounded lead recovery decisions; never worker restarts or replacement.
V9 adds typed lead recovery, checked candidate submission and repeated-action pause.
Unsupported dimensions fail before work starts.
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
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 9:
            return OrganizationV9.from_dict(value)
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 8:
            return OrganizationV8.from_dict(value)
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 7:
            return OrganizationV7.from_dict(value)
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 6:
            return OrganizationV6.from_dict(value)
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 5:
            return OrganizationV5.from_dict(value)
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 4:
            return OrganizationV4.from_dict(value)
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 3:
            return OrganizationV3.from_dict(value)
        if cls is Organization and isinstance(value, dict) and type(value.get('version')) is int and value['version'] == 2:
            return OrganizationV2.from_dict(value)
        # JSON requires every field: omission is not permission to choose policy.
        expected = {f.name for f in fields(cls)}
        if not isinstance(value, dict) or set(value) != expected:
            raise ValueError('Organization requires exactly: ' + ', '.join(sorted(expected)))
        return cls(**value)

    def runtime_limitations(self):
        reasons = []
        if self.version < 4 and self.strategy not in ('direct', 'decomposition'):
            reasons.append('Independent/collaborative same-problem execution is not implemented yet (C3)')
        if self.version == 1 and self.max_active_solvers is not None:
            reasons.append('Version 1 preserves legacy concurrency; use OrganizationV2 for an enforced solver limit')
        if self.version < 3 and self.communication != 'legacy':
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


@dataclass(frozen=True)
class OrganizationV3(OrganizationV2):
    """Explicit communication policies and cumulative message delivery limits."""
    SCHEMA_VERSION: ClassVar[int] = 3
    version: int = 3
    communication: str = 'direct_peer'
    max_messages: int = 100
    max_message_bytes: int = 128_000

    def __post_init__(self):
        super().__post_init__()
        if self.communication == 'legacy':
            raise ValueError('Version 3 requires an explicit communication policy; use V1/V2 for legacy')
        for name in ('max_messages', 'max_message_bytes'):
            if type(getattr(self, name)) is not int or getattr(self, name) < 0:
                raise ValueError(name + ' must be a nonnegative integer')

    def runtime_limitations(self):
        reasons = super().runtime_limitations()
        if self.communication in ('isolated', 'coordinator_mediated') and self.population != 'fixed':
            reasons.append('Restricted communication currently requires fixed assignments and artifact-only execution')
        return reasons


@dataclass(frozen=True)
class OrganizationV4(OrganizationV3):
    """Host-declared fixed same-problem approaches; no adaptive spawn bypass."""
    SCHEMA_VERSION: ClassVar[int] = 4
    version: int = 4
    strategy: str = 'collaborative_exploration'
    population: str = 'fixed'
    workers: int | None = 2
    approaches: tuple[str, ...] = ('Construct a solution', 'Seek counterexamples and alternatives')

    def __post_init__(self):
        super().__post_init__()
        if self.population != 'fixed' or self.workers < 2:
            raise ValueError('Exploration requires a fixed population of at least two workers')
        if self.strategy not in ('independent_attempts', 'collaborative_exploration'):
            raise ValueError('V4 requires a same-problem exploration strategy; use V3 for decomposition')
        if (not isinstance(self.approaches, (list, tuple)) or len(self.approaches) != self.workers
                or any(not isinstance(a, str) or not a.strip() or len(a) > 4000 for a in self.approaches)):
            raise ValueError('Provide one nonempty approach per worker, at most 4000 characters each')
        approaches = tuple(a.strip() for a in self.approaches)
        if len({' '.join(a.casefold().split()) for a in approaches}) != self.workers:
            raise ValueError('Declare distinct approaches for intentional exploration')
        object.__setattr__(self, 'approaches', approaches)
        if (self.strategy == 'independent_attempts') != (self.communication == 'isolated'):
            raise ValueError('Independent attempts require isolated communication; collaborative exploration requires peer or coordinator communication')


@dataclass(frozen=True)
class OrganizationV5(OrganizationV4):
    """Opt-in lifetime capacity reserved for the lead's completed synthesis."""
    SCHEMA_VERSION: ClassVar[int] = 5
    version: int = 5
    final_review_slots: int = 1

    def __post_init__(self):
        super().__post_init__()
        if (type(self.final_review_slots) is not int or not 1 <= self.final_review_slots <= self.verifier_slots
                or self.verification == 'disabled'):
            raise ValueError('final_review_slots must be a positive integer within the enabled verifier pool')


@dataclass(frozen=True)
class OrganizationV6(OrganizationV5):
    """Accountable investigations, distinct from accepted final deliverables."""
    SCHEMA_VERSION: ClassVar[int] = 6
    version: int = 6


@dataclass(frozen=True)
class OrganizationV7(OrganizationV6):
    """Persist host work cards without changing V6 acceptance or authority."""
    SCHEMA_VERSION: ClassVar[int] = 7
    version: int = 7


@dataclass(frozen=True)
class OrganizationV8(OrganizationV7):
    """Explicit recovery accounting and small lead-owned follow-ups."""
    SCHEMA_VERSION: ClassVar[int] = 8
    version: int = 8
    max_recovery_decisions: int = 3
    max_followup_actions: int = 4

    def __post_init__(self):
        super().__post_init__()
        for name in ('max_recovery_decisions', 'max_followup_actions'):
            if type(getattr(self, name)) is not int or not 1 <= getattr(self, name) <= 20:
                raise ValueError(name + ' must be an integer from 1 to 20')


@dataclass(frozen=True)
class OrganizationV9(OrganizationV8):
    """Typed lead recovery actions with checked submission and repeat-pause guard."""
    SCHEMA_VERSION: ClassVar[int] = 9
    version: int = 9
    max_repeated_actions: int = 3

    def __post_init__(self):
        super().__post_init__()
        if type(self.max_repeated_actions) is not int or not 2 <= self.max_repeated_actions <= 10:
            raise ValueError('max_repeated_actions must be an integer from 2 to 10')


def legacy_organization(task):
    """Describe legacy choices without changing or backfilling saved tasks."""
    mode = task.features.mode
    workers = task.organization.workers if isinstance(task.organization, OrganizationV4) else len(task.fixed_subtasks)
    return Organization(strategy='direct' if mode == 'single' else 'decomposition',
        population=mode, workers=0 if mode == 'single' else workers if mode == 'fixed' else None,
        verification='required' if task.require_verification else
                     'optional' if task.features.verification and mode != 'single' else 'disabled')


def validate_execution(task):
    organization = task.organization
    if organization is None:
        return  # Preserve legacy validation/behavior, including historical runs.
    if not isinstance(organization, Organization):
        raise ValueError('Use Organization.from_dict for serialized organization settings')
    if isinstance(organization, OrganizationV6):
        from .presets import validate_artifact_only
        validate_artifact_only(task.context)
        if task.context.get('artifact_only') is not True:
            raise ValueError('V6 investigation outcomes currently require artifact-only execution; programming/research handoffs retain their existing checks')
    reasons = organization.runtime_limitations()
    if reasons:
        raise ValueError('Organization cannot execute: ' + '; '.join(reasons))
    expected = legacy_organization(task)
    if isinstance(organization, OrganizationV4):
        if task.fixed_subtasks:
            raise ValueError('Exploration uses the full objective and declared approaches, not fixed_subtasks')
        assignments = task.context.get('fixed_file_assignments')
        if assignments is not None and (not isinstance(assignments, list) or len(assignments) != organization.workers):
            raise ValueError('fixed_file_assignments must contain one file list per exploration worker')
        names = ('population', 'verification')
    else:
        names = ('strategy', 'population', 'workers', 'verification') if isinstance(organization, OrganizationV3) else ('strategy', 'population', 'workers', 'communication', 'verification')
    different = [name for name in names
                 if getattr(organization, name) != getattr(expected, name)]
    if different:
        raise ValueError('Organization conflicts with legacy task settings: ' + ', '.join(different))
    if isinstance(organization, OrganizationV3):
        if not task.features.shared_workspace:
            raise ValueError('V3 artifact visibility is controlled by communication policy; shared_workspace must be enabled')
        if organization.communication == 'direct_peer' and not task.features.peer_messaging:
            raise ValueError('Direct-peer communication requires peer_messaging enabled')
        if organization.communication != 'direct_peer' and (task.context.get('python_sandbox') or task.context.get('web_research') or task.context.get('research_contract')):
            raise ValueError('Restricted communication currently supports artifact-only runs, not shared programming/research tools')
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
    scope = ('artifact_only_no_tools_or_context_hooks' if organization.communication != 'direct_peer' else 'shared_solver_tools') if isinstance(organization, OrganizationV3) else 'legacy_tools'
    if isinstance(organization, OrganizationV6):
        scope = 'artifact_only_no_tools_or_context_hooks'
    return {'organization': asdict(organization), 'runtime_dimensions_supported': not reasons, 'execution_scope': scope,
            'limitations': reasons,
            'note': 'Schema validation only. Task features, fixed assignments and lifetime budgets are checked at execution admission. '
                    'Workers exclude the lead and verifiers. Solver concurrency includes lead/workers/synthesizers, not verifiers. '
                    'V2 through V9 role pools are lifetime limits reserved within the global agent budget; V1 does not add role pools. '
                    'Null concurrency retains legacy scheduling within hard budgets. Legacy communication retains existing per-channel rules; '
                    'it does not claim isolated or direct-peer swarm enforcement.'}
