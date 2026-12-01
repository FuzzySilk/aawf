"""Atomic hierarchical reservations for one asyncio event loop.

Every child charge also charges its ancestors. In-flight calls reserve their worst
case before any await, so siblings cannot each spend the same remaining budget.
"""
from dataclasses import dataclass
from .models import Budget, positive


class BudgetExceeded(RuntimeError):
    def __init__(self, message, diagnostics=None):
        super().__init__(message)
        self.diagnostics = diagnostics or {}


@dataclass
class Account:
    parent: str | None
    token_limit: int
    cost_limit: float
    tokens: int = 0
    cost: float = 0
    reserved_tokens: int = 0
    reserved_cost: float = 0
    worker_branch: bool = False


class Ledger:
    def __init__(self, budget: Budget, completion_reserve_percent=0):
        self.budget = budget
        if type(completion_reserve_percent) is not int or not 0 <= completion_reserve_percent < 100:
            raise ValueError("Completion reserve must be an integer percentage from 0 to 99")
        self.completion_reserve_percent = completion_reserve_percent
        self.accounts: dict[str, Account] = {}
        self.tool_calls = 0
        self.uncertain_calls = 0
        self.overrun = False

    def add(self, agent_id, parent=None, tokens=None, cost=None):
        available_tokens, available_cost = self.remaining(parent) if parent else (self.budget.max_tokens, self.budget.max_external_cost)
        tokens = available_tokens if tokens is None else tokens
        cost = available_cost if cost is None else cost
        positive(tokens, "child tokens")
        positive(cost, "child cost", zero=True)
        if not isinstance(tokens, int) or tokens > available_tokens or cost > available_cost + 1e-12:
            raise BudgetExceeded("Child budget exceeds its parent's remaining budget")
        self.accounts[agent_id] = Account(parent, tokens, cost)

    def chain(self, agent_id):
        while agent_id:
            account = self.accounts[agent_id]
            yield account
            agent_id = account.parent

    def worker_remaining(self, include_reserved=True):
        fraction = 100 - self.completion_reserve_percent
        branches = [a for a in self.accounts.values() if a.worker_branch]
        return (self.budget.max_tokens * fraction // 100 - sum(
                    a.tokens + (a.reserved_tokens if include_reserved else 0) for a in branches),
                self.budget.max_external_cost * fraction / 100 - sum(
                    a.cost + (a.reserved_cost if include_reserved else 0) for a in branches))

    def remaining(self, agent_id):
        chain = list(self.chain(agent_id))
        tokens = min(a.token_limit - a.tokens - a.reserved_tokens for a in chain)
        cost = min(a.cost_limit - a.cost - a.reserved_cost for a in chain)
        if self.completion_reserve_percent and any(a.worker_branch for a in chain):
            pool_tokens, pool_cost = self.worker_remaining()
            return min(tokens, pool_tokens), min(cost, pool_cost)
        return tokens, cost

    def reserve(self, agent_id, tokens=0, cost=0):
        positive(tokens, "tokens", zero=True)
        positive(cost, "cost", zero=True)
        remaining_tokens, remaining_cost = self.remaining(agent_id)
        if self.overrun or tokens > remaining_tokens or cost > remaining_cost + 1e-12:
            blocked = []
            if self.overrun:
                blocked.append('prior_overrun')
            if tokens > remaining_tokens:
                blocked.append('tokens')
            if cost > remaining_cost + 1e-12:
                blocked.append('cost')
            diagnostics = {
                'requested_tokens': tokens, 'requested_cost': cost,
                'available_tokens': remaining_tokens, 'available_cost': remaining_cost,
                'token_shortfall': max(0, tokens - remaining_tokens),
                'cost_shortfall': max(0, cost - remaining_cost) if 'cost' in blocked else 0,
                'blocking_limits': blocked, 'limiting_accounts': [],
            }
            current = agent_id
            detail = ''
            if self.completion_reserve_percent and any(a.worker_branch for a in self.chain(agent_id)):
                pool_tokens, pool_cost = self.worker_remaining()
                if tokens > pool_tokens or cost > pool_cost + 1e-12:
                    diagnostics['completion_reserve_percent'] = self.completion_reserve_percent
                    detail = f' Worker branches share a ceiling protecting {self.completion_reserve_percent}% for integration, tests, review and revisions.'
            for account in self.chain(agent_id):
                if (tokens > account.token_limit - account.tokens - account.reserved_tokens
                        or cost > account.cost_limit - account.cost - account.reserved_cost + 1e-12):
                    if current == agent_id and account.parent:
                        detail += ' The child allocation cannot fit this request; inspect its limits and parent headroom before continuing.'
                    diagnostics['limiting_accounts'].append({
                        'agent_id': current, 'token_limit': account.token_limit, 'cost_limit': account.cost_limit,
                        'spent_tokens': account.tokens, 'spent_cost': account.cost,
                        'reserved_tokens': account.reserved_tokens, 'reserved_cost': account.reserved_cost,
                    })
                current = account.parent
            raise BudgetExceeded(
                'Insufficient shared token or cost budget. Blocked by: ' + ', '.join(blocked) + '. '
                f'Next call requires a reservation of {tokens:,} tokens / ${cost:.8f}; '
                f'available after in-flight reservations: {remaining_tokens:,} tokens / ${remaining_cost:.8f}. '
                f'Shortfall: {diagnostics["token_shortfall"]:,} tokens / ${diagnostics["cost_shortfall"]:.8f}. '
                'Reservation is an admission estimate, not an additional charge or a guarantee of completion.' + detail,
                diagnostics)
        for account in self.chain(agent_id):
            account.reserved_tokens += tokens
            account.reserved_cost += cost
        return (agent_id, tokens, cost)

    def blocked_by_reservations(self, agent_id, tokens, cost):
        """Whether unsettled calls, rather than spent budget, prevent admission.

        This never grants a reservation: actual admission must be retried after
        settlement, which may charge the full reserved amount or report overrun.
        """
        chain = list(self.chain(agent_id))
        available_tokens, available_cost = self.remaining(agent_id)
        if self.completion_reserve_percent and any(a.worker_branch for a in chain):
            settled_tokens, settled_cost = self.worker_remaining(include_reserved=False)
            if tokens > settled_tokens or cost > settled_cost + 1e-12:
                return False
        return (not self.overrun
                and (tokens > available_tokens or cost > available_cost + 1e-12)
                and all(tokens <= a.token_limit - a.tokens
                        and cost <= a.cost_limit - a.cost + 1e-12 for a in chain))

    def settle(self, reservation, tokens, cost, uncertain=False):
        positive(tokens, "reported tokens", zero=True)
        positive(cost, "reported cost", zero=True)
        agent_id, reserved_tokens, reserved_cost = reservation
        self.uncertain_calls += int(uncertain)
        for account in self.chain(agent_id):
            account.reserved_tokens -= reserved_tokens
            account.reserved_cost -= reserved_cost
            account.tokens += tokens
            account.cost += cost
            self.overrun |= account.tokens > account.token_limit or account.cost > account.cost_limit + 1e-9
        self.overrun |= tokens > reserved_tokens or cost > reserved_cost + 1e-9
        if self.overrun:
            raise BudgetExceeded("Provider usage exceeded reservation; actual usage recorded, further calls stopped")

    def count_tool(self):
        if self.tool_calls >= self.budget.max_tool_calls:
            raise BudgetExceeded("Tool-call budget exhausted")
        self.tool_calls += 1

    def totals(self, root_id):
        account = self.accounts[root_id]
        return {"total_tokens": account.tokens, "external_cost": round(account.cost, 8),
                "tool_calls": self.tool_calls, "uncertain_calls": self.uncertain_calls,
                "budget_overrun": self.overrun}
