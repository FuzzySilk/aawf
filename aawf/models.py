"""Serializable contracts. Provider output never controls runtime policy."""
from dataclasses import asdict, dataclass, field
import math
from typing import Any
from .organization import Organization, OrganizationV4, validate_execution


def positive(value: float, name: str, zero: bool = False) -> None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or (value < 0 if zero else value <= 0):
        raise ValueError(f"{name} must be finite and {'nonnegative' if zero else 'positive'}")


@dataclass(frozen=True)
class Budget:
    max_agents: int = 5  # Lifetime count, including lead and verifiers.
    max_agent_depth: int = 2
    max_tokens: int = 200_000
    max_tool_calls: int = 100
    max_wall_time: float = 120
    max_external_cost: float = 5.0
    max_steps_per_agent: int = 60
    max_output_tokens: int = 2048
    max_action_retries: int = 2  # Additional attempts; also consume ordinary agent steps.

    def __post_init__(self):
        for name, value in asdict(self).items():
            positive(value, name, zero=name in {"max_agent_depth", "max_external_cost", "max_tool_calls", "max_action_retries"})
            if name not in {"max_wall_time", "max_external_cost"} and not isinstance(value, int):
                raise ValueError(f"{name} must be an integer")
        if self.max_action_retries > 5:
            raise ValueError("max_action_retries must be between 0 and 5")


@dataclass(frozen=True)
class Features:
    mode: str = "adaptive"  # single | fixed | adaptive
    peer_messaging: bool = True
    shared_workspace: bool = True
    context_forking: bool = True
    verification: bool = True
    agent_visibility: bool = True

    def __post_init__(self):
        if self.mode not in {"single", "fixed", "adaptive"}:
            raise ValueError("Unknown execution mode")


@dataclass(frozen=True)
class WorkerBrief:
    worker: int
    text: str
    share_with_verifiers: bool = False

    def __post_init__(self):
        if type(self.worker) is not int or self.worker < 1:
            raise ValueError("Choose a worker number starting at 1 for each brief")
        if not isinstance(self.text, str) or not self.text.strip() or len(self.text) > 8000:
            raise ValueError("A worker brief needs nonempty text up to 8,000 characters")
        if type(self.share_with_verifiers) is not bool:
            raise ValueError("Verifier access to a brief must be true or false")


@dataclass(frozen=True)
class Task:
    objective: str
    acceptance_criteria: tuple[str, ...] = ()
    constraints: tuple[str, ...] = ()
    context: dict[str, Any] = field(default_factory=dict)
    budget: Budget = field(default_factory=Budget)
    features: Features = field(default_factory=Features)
    require_verification: bool = True
    fixed_subtasks: tuple[str, ...] = ()
    validation_version: int = 1  # 0 only for historical tasks / explicit legacy fixtures.
    organization: Organization | None = None  # None preserves the original mode/feature contract.
    worker_briefs: tuple[WorkerBrief, ...] = ()
    evidence_packets: tuple[str, ...] = ()  # Opt-in host source per numbered worker.

    def __post_init__(self):
        if not self.objective.strip():
            raise ValueError("Task objective cannot be empty")
        if type(self.validation_version) is not int or self.validation_version not in (0, 1):
            raise ValueError("Unsupported validation version")
        for values in (self.acceptance_criteria, self.constraints):
            if not isinstance(values, (list, tuple)) or len(values) > 50 or any(not isinstance(v, str) or not v.strip() for v in values):
                raise ValueError("Acceptance criteria and constraints need at most 50 nonempty strings each")
        if self.require_verification and (not self.features.verification or self.features.mode == "single"):
            raise ValueError("Independent verification requires a verifier slot and verification enabled")
        if "reviewed_program_summary" in self.context:
            enabled = self.context["reviewed_program_summary"]
            if type(enabled) is not bool or (enabled and not (
                    self.context.get("python_sandbox") is True and self.require_verification and self.validation_version == 1)):
                raise ValueError("Reviewed program summary requires verified Python build mode and criterion checks")
        if self.features.mode == "fixed" and not self.fixed_subtasks and not isinstance(self.organization, OrganizationV4):
            raise ValueError("Fixed mode requires explicit fixed_subtasks for a reproducible baseline")
        if not isinstance(self.worker_briefs, (list, tuple)):
            raise ValueError("Worker briefs must be a list")
        briefs = []
        for entry in self.worker_briefs:
            if isinstance(entry, dict) and {'worker', 'text'} <= entry.keys() <= {'worker', 'text', 'share_with_verifiers'}:
                entry = WorkerBrief(**entry)
            if not isinstance(entry, WorkerBrief):
                raise ValueError("Each worker brief needs a worker number and text, with optional verifier access")
            briefs.append(entry)
        if briefs:
            if self.features.mode != 'fixed' or not self.fixed_subtasks or self.context.get('python_sandbox') is not True:
                raise ValueError("Worker briefs require fixed-team Python build mode with explicit worker assignments")
            recipients = {brief.worker for brief in briefs}
            if max(recipients) > len(self.fixed_subtasks) or len(recipients) != len(briefs):
                raise ValueError("Assign at most one brief per worker and use an existing worker number")
        object.__setattr__(self, 'worker_briefs', tuple(sorted(briefs, key=lambda b: b.worker)))
        packets = self.evidence_packets
        if not isinstance(packets, (list, tuple)):
            raise ValueError("Evidence packets must be an ordered list")
        if packets:
            from .organization import OrganizationV3
            org = self.organization
            if (self.features.mode != 'fixed' or not isinstance(org, OrganizationV3)
                    or org.population != 'fixed' or len(packets) != org.workers):
                raise ValueError("Evidence packets require one entry per fixed worker and an explicit communication policy")
            if any(not isinstance(p, str) or len(p.encode('utf-8')) > 8192 or (p and not p.strip()) for p in packets):
                raise ValueError("Each evidence packet must be empty or contain up to 8192 UTF-8 bytes")
        object.__setattr__(self, 'evidence_packets', tuple(packets))
        exchange = self.context.get('swarm_exchange', 'standard')
        if exchange != 'standard':
            from .organization import OrganizationV3
            org = self.organization
            if (exchange not in ('scheduled', 'autonomous') or self.features.mode != 'fixed'
                    or not isinstance(org, OrganizationV3) or org.population != 'fixed'
                    or org.communication != 'direct_peer'):
                raise ValueError('Swarm exchange requires scheduled or autonomous mode and a fixed direct-peer team')
        relay = self.context.get('relay_evidence', False)
        if type(relay) is not bool or (relay and (exchange != 'autonomous' or not any(packets)
                                                  or not self.features.agent_visibility)):
            raise ValueError('Lead evidence retrieval requires an autonomous swarm with visible agents and evidence packets')
        review_packets = self.context.get('review_packets', False)
        if type(review_packets) is not bool or (review_packets and (
                exchange != 'autonomous' or not any(packets) or not self.require_verification
                or not self.features.verification)):
            raise ValueError('Packet review requires an autonomous swarm, evidence packets and independent review')
        policy = self.context.get('swarm_completion', 'strict')
        if policy != 'strict':
            from .organization import OrganizationV6
            if (policy != 'accounted' or exchange != 'autonomous'
                    or (self.context.get('execution_preset') or {}).get('name') not in (None, 'collaborative_swarm')
                    or isinstance(self.organization, OrganizationV6)
                    or not self.require_verification or not self.features.verification
                    or self.context.get('fixed_file_assignments') is not None):
                raise ValueError('Accounted completion requires an autonomous, independently reviewed swarm '
                                 'without fixed file assignments or mandatory investigation reports')
        validate_execution(self)


@dataclass
class Agent:
    id: str
    task_id: str
    parent_id: str | None
    objective: str
    role: str
    depth: int
    tools: tuple[str, ...]
    snapshot: dict[str, Any]
    status: str = "pending"
    steps: int = 0
    last_result: Any = None
    history: list[dict[str, Any]] = field(default_factory=list)
    summary: str = ""
    verification_target: str | None = None
    turns_used: int = 0
    display_name: str = ''  # Host-only label; empty in historical checkpoints.
    blocker_refreshed: bool = False
    exchange_draft: str = ''
    standby_summary: str = ''
    standby_from: str = ''
    standby_request: str = ''
    standby_count: int = 0
    fixed_worker_number: int | None = None  # Bound by the host at fixed-team startup.


@dataclass(frozen=True)
class TaskResult:
    task_id: str
    status: str
    answer_or_artifact: Any
    verified: bool
    confidence: float | None
    evidence: list[str]
    open_questions: list[str]
    agents_used: int
    cost: dict[str, Any]
    elapsed_time: float
    verification_summary: list[dict[str, Any]]

    def to_dict(self):
        return asdict(self)
