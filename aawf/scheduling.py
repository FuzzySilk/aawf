"""Host role admission and cancellation-safe solver turn scheduling (organization v2)."""
import asyncio
from contextlib import asynccontextmanager
from typing import AsyncContextManager, Protocol

from .budgets import BudgetExceeded
from .models import Agent
from .organization import OrganizationV2, OrganizationV5
from .tools import PolicyDenied


class TurnScheduler(Protocol):
    """Solver execution and suspension on the host's event loop."""
    def turn(self, agent: Agent) -> AsyncContextManager[None]:
        """Admit a turn and release its slot even on cancellation."""
        ...

    def suspended(self, agent: Agent) -> AsyncContextManager[None]:
        """Release a held slot while waiting. Reacquire only on normal wake."""
        ...


class ExecutionAdmission:
    def __init__(self, controller):
        self.c = controller
        config = controller.task.organization
        self.config = config if isinstance(config, OrganizationV2) else None
        self.limit = self.config.max_active_solvers if self.config else None
        self.semaphore = asyncio.Semaphore(self.limit) if self.limit is not None else None
        self.active = set()
        self.waiting = set()

    def counts(self, agents=None):
        agents = self.c.agents.values() if agents is None else agents
        counts = {'coordinator': 0, 'worker': 0, 'verifier': 0}
        for agent in agents:
            role = {'lead': 'coordinator', 'worker': 'worker', 'synthesizer': 'worker', 'verifier': 'verifier'}.get(agent.role)
            if role is None:
                raise PolicyDenied('Unknown role in versioned organization')
            counts[role] += 1
        return counts

    def caps(self):
        return {role: getattr(self.config, role + '_slots') for role in ('coordinator', 'worker', 'verifier')}

    def check_spawn(self, role, parent):
        if not self.config:
            return
        group = {'lead': 'coordinator', 'worker': 'worker', 'synthesizer': 'worker', 'verifier': 'verifier'}.get(role)
        if group is None or (role == 'lead') != (parent is None):
            raise PolicyDenied('Only the root may occupy the lead/coordinator slot')
        if self.counts()[group] >= self.caps()[group]:
            raise PolicyDenied(group.capitalize() + ' lifetime slot limit reached; role pools cannot borrow reserved slots')

    def check_roster(self, agents):
        if self.config and any(count > self.caps()[role] for role, count in self.counts(agents).items()):
            raise ValueError('Saved roster exceeds its immutable organization role capacity')

    def review_plan(self):
        """Forecast fresh reviews after meeting outstanding fixed worker commitments."""
        counts = self.counts()
        task = self.c.task
        available = max(0, task.budget.max_agents - len(self.c.agents))
        fixed = (self.config.workers if self.config and self.config.population == 'fixed'
                 else len(task.fixed_subtasks) if task.features.mode == 'fixed' else 0)
        outstanding = max(0, fixed - counts['worker'])
        reviews = max(0, available - outstanding)
        if self.config:
            reviews = min(reviews, self.config.verifier_slots - counts['verifier'])
        if not task.features.verification or task.features.mode == 'single':
            reviews = 0
        return {'remaining_global_slots': available, 'unstarted_fixed_workers': outstanding,
                'new_review_attempts_available': reviews,
                'additional_rechecks_after_next_review': max(0, reviews - 1),
                'note': 'Each fresh review or recheck uses a lifetime slot. Early reviews and additional '
                        'adaptive hires can reduce final review capacity. Token and cost admission apply separately.'}

    def completion_check(self, artifact_ids=()):
        if not self.config or self.config.population != 'fixed':
            return
        workers = [a for a in self.c.agents.values() if a.role in ('worker', 'synthesizer')]
        exceptions = self.c.exchange.exceptions(artifact_ids)
        if self.c.exchange.accounted and any(self.c._artifact(ref)['author'] != self.c.root_id for ref in artifact_ids):
            raise PolicyDenied('Accounted completion requires a lead-authored final answer')
        if len(workers) != self.config.workers or any(
                (a.status != 'completed' and a.id not in exceptions) or a.turns_used == 0 for a in workers):
            if self.c.exchange.accounted:
                raise PolicyDenied('Each worker must complete or have a documented failure or blocker with a '
                                   'prior contribution visible to the lead. Publish the final answer after all workers stop.')
            raise PolicyDenied('Fixed population incomplete: every requested worker must execute and complete; cancelled or missing workers cannot count as a completed experiment')

    def review_capacity(self):
        if not isinstance(self.config, OrganizationV5):
            return None
        used = sum(a.role == 'verifier' and a.snapshot.get('final_review_reserved') is True for a in self.c.agents.values())
        remaining = self.config.verifier_slots - self.counts()['verifier']
        reserved = max(0, self.config.final_review_slots - used)
        return {'remaining_verifier_slots': remaining, 'remaining_final_review_slots': reserved,
                'available_candidate_review_slots': max(0, remaining - reserved),
                'instruction': ('Final-review slots require a lead-authored synthesis after every worker is accounted for, '
                                if self.c.exchange.accounted else
                                'Final-review slots are reserved for a lead-authored synthesis after every worker completes, ') +
                    'with every submitted attempt in its evidence graph. Workers should submit their own candidates to the lead. '
                    'Unless the task requests intermediate review, save reviewers for the completed synthesis. '
                    'A placeholder saying work is still awaited is not a finished candidate. '
                    'Earlier candidate reviews use only unreserved slots. Slots are lifetime totals, including failed reviews; '
                    'the reserve guarantees neither correct answers nor enough budget. Evidence references are provenance, not proof of use.'}

    def admit_review(self, agent, artifact):
        capacity = self.review_capacity()
        if capacity is None:
            return False
        eligible = False
        if agent.id == self.c.root_id and artifact['author'] == agent.id:
            try:
                self.completion_check([artifact['id']])
                self.c.exploration.check_completion(agent, [artifact['id']], [])
                eligible = True
            except PolicyDenied:
                pass
        if eligible:
            return capacity['remaining_final_review_slots'] > 0
        if capacity['available_candidate_review_slots'] == 0 and capacity['remaining_final_review_slots'] > 0:
            raise PolicyDenied('Remaining verifier capacity is reserved for final synthesis. The lead must publish its own '
                               'candidate after every worker completes and cite every submitted attempt, including rejected alternatives. '
                               'Submit worker candidates without requesting another early review.')
        return False

    async def acquire(self, agent):
        if self.semaphore is None or agent.role == 'verifier' or agent.id in self.active:
            return
        if self.c._halt.is_set():
            raise BudgetExceeded('Task halted while waiting for solver capacity')
        self.waiting.add(agent.id)
        try:
            if self.semaphore.locked():
                self.c.emit('SOLVER_SLOT_WAIT', {'limit': self.limit}, agent)
            await self.semaphore.acquire()
        finally:
            self.waiting.discard(agent.id)
        self.active.add(agent.id)
        self.c.emit('SOLVER_SLOT_ACQUIRED', {'active': len(self.active), 'limit': self.limit}, agent)

    def release(self, agent):
        if agent.id in self.active:
            self.active.remove(agent.id)
            self.semaphore.release()
            self.c.emit('SOLVER_SLOT_RELEASED', {'active': len(self.active), 'limit': self.limit}, agent)

    @asynccontextmanager
    async def turn(self, agent):
        await self.acquire(agent)
        try:
            yield
        finally:
            self.release(agent)

    @asynccontextmanager
    async def suspended(self, agent):
        held = agent.id in self.active
        self.release(agent)
        # Cancellation/errors propagate without reacquiring a slot during teardown.
        yield
        if held:
            await self.acquire(agent)

    def context(self):
        if not self.config:
            return {}
        return {**({'final_review_capacity': self.review_capacity()} if isinstance(self.config, OrganizationV5) else {}),
                'lifetime_role_limits': self.caps(), 'lifetime_roles_used': self.counts(),
                'max_active_solvers': self.limit, 'active_solver_turns': len(self.active),
                'queued_solvers': len(self.waiting),
                'note': 'Role slots are lifetime totals, not recycled. Solver turns include model and tool execution; '
                        'waiting for peers or usage settlement releases a slot. Independent verifiers use their own role pool '
                        'and do not consume solver concurrency. All share the global budget.'}
