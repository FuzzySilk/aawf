"""Deterministic task controller; the provider chooses actions, never authority."""
import asyncio
import copy
import inspect
import json
import time
from dataclasses import asdict
from pathlib import Path
from typing import Callable

from .budgets import BudgetExceeded, Ledger
from .models import Agent, Task, TaskResult, positive
from .providers import Decision, Provider, ProviderError, Usage
from .store import Store, canonical, identifier
from .tools import Permission, PolicyDenied, Registry
from .validation import requirements, contract_hash, validate_checks, report_covers_contract
from .context import CONTEXT_SECTIONS, focus_worker_context, focus_verifier_context, focus_research_context, focus_artifact_context
from .research import workflow as research_workflow
from .identity import agent_names, role_label

TERMINAL = {"completed", "blocked", "failed", "cancelled", "budget_exhausted", "paused"}
VERIFICATION_TYPES = {"independent_review", "reproduction", "source_check", "test_execution", "counterexample_search"}


class VerificationRequired(PolicyDenied):
    """Completion remains denied; structured feedback identifies the exact targets."""
    def __init__(self, targets):
        super().__init__("Every final artifact needs a passing independent verification with no failed/unresolved reports. "
                         "Follow verification_required for the exact artifact IDs; old reviews do not cover new revisions. "
                         "Verifier-authored evidence usually supports a reviewed deliverable; select that deliverable rather than requesting review of its review notes unless those notes are intentionally your final output.")
        self.targets = targets


def text(value, name, limit=50_000):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{name} must be nonempty text, at most {limit} characters")
    return value


def strings(value, name):
    if not isinstance(value, list) or len(value) > 100 or any(not isinstance(x, str) or len(x) > 50_000 for x in value):
        raise ValueError(f"{name} must be a list of at most 100 strings")
    return value


def validate_confidence(value):
    if value is None:
        return None
    positive(value, "confidence", zero=True)
    if value > 1:
        raise ValueError("Confidence must be between 0 and 1")
    return value


def normalized(value):
    return " ".join(value.casefold().split()).rstrip(".!?")


class Controller:
    """One controller runs exactly one task. All mutation stays on its event loop.

    approval(tool, arguments, agent_id) and acceptance(task, final_artifacts) are
    trusted host callbacks. Model output cannot install or replace callbacks.
    """
    def __init__(self, task: Task, provider: Provider, store: Store | str | Path,
                 tools: Registry | None = None, approval: Callable | None = None,
                 acceptance: Callable | None = None, context_provider: Callable | None = None,
                 review_gate: Callable | None = None, verification_gate: Callable | None = None,
                 candidate_contract=None):
        self.task = copy.deepcopy(task)
        self.provider = provider
        self.store = store if isinstance(store, Store) else Store(store)
        self.tools = tools or Registry()
        self.approval = approval
        self.acceptance = acceptance
        self.context_provider = context_provider
        self.review_gate = review_gate
        self.verification_gate = verification_gate
        self.program_delivery = None  # Enabled only by the trusted Python program host.
        self.repair_workflow = None  # Enabled by the trusted Python program host.
        self.action_observer = None  # Trusted host feedback; never supplied by an agent.
        self.file_ownership = None
        self.id = identifier("task")
        self.agents: dict[str, Agent] = {}
        self.runners: dict[str, asyncio.Task] = {}
        self.mailboxes: dict[str, list] = {}
        self.ledger = Ledger(task.budget, task.context.get('completion_reserve_percent', 0))
        self.root_id = ""
        self._resumed_agents = set()
        self._resume_limit_changes = {}
        self.started = 0.0
        self.final = None
        self._used = False
        self._halt = asyncio.Event()
        self._budget_changed = asyncio.Event()
        self._stop_requested = False
        self._pause_requested = False
        self._resuming = False
        self._elapsed_before = 0.0
        self._pending_messages = {}
        from .scheduling import ExecutionAdmission
        self.admission = ExecutionAdmission(self)
        from .communication import CommunicationPolicy
        self.communication = CommunicationPolicy(self)
        self.communication.validate_host()
        from .exploration import ExplorationPolicy
        self.exploration = ExplorationPolicy(self)
        from .waiting import PeerWaits
        self.peer_waits = PeerWaits(self)
        from .candidate_checks import CandidateChecks
        self.candidate_checks = CandidateChecks(self, candidate_contract)
        from .work_ledger import WorkLedger
        self.work_ledger = WorkLedger(self)
        from .lead_recovery import LeadRecovery
        self.lead_recovery = LeadRecovery(self)
        from .recovery_finalization import requirements
        requirements(self)
        from .recovery_actions import RecoveryActions
        self.recovery_actions = RecoveryActions(self)

    def request_pause(self):
        if self.final or self._pause_requested:
            return
        self._pause_requested = True
        self._halt.set()
        self.emit('TASK_PAUSE_REQUESTED', {'reason': 'Paused by user'})
        for runner in self.runners.values():
            if not runner.done():
                runner.cancel()

    def request_stop(self):
        """Host control, called on the controller's event loop; not a model action."""
        if self._stop_requested or self.final:
            return
        self._stop_requested = True
        self._halt.set()
        self.emit("TASK_STOP_REQUESTED", {"reason": "Stopped by user"})
        for runner in self.runners.values():
            if not runner.done():
                runner.cancel()

    def emit(self, kind, payload, agent=None, **cost):
        event = self.store.event(self.id, kind, payload, agent.id if agent else None, **cost)
        self.work_ledger.sync()
        return event

    def _save_agent(self, agent, event):
        if not agent.display_name:
            agent.display_name = self.agent_names()[agent.id]
        record = {k: v for k, v in asdict(agent).items() if k not in {"history", "last_result"}}
        self.store.put(self.id, "agent", record, event, agent.id)
        self.work_ledger.sync()

    def _new_agent(self, objective, parent=None, role="worker", snapshot=None,
                   tools=None, budget=None, verification_target=None, files=None, fixed_worker_number=None):
        self.admission.check_spawn(role, parent)
        if len(self.agents) >= self.task.budget.max_agents:
            raise PolicyDenied("Lifetime agent cap reached (includes verifiers); reuse existing workers or stop")
        depth = parent.depth + 1 if parent else 0
        if depth > self.task.budget.max_agent_depth:
            raise PolicyDenied("Agent depth limit reached")
        allowed = parent.tools if parent else self.tools.names()
        selected = tuple(tools) if tools is not None else allowed
        if not set(selected).issubset(allowed):
            raise PolicyDenied("Children cannot acquire tools their parent lacks")
        if role == "verifier":
            selected = tuple(n for n in selected if self.tools.get(n).risk == "low" and self.tools.get(n).permission == Permission.AUTO)
        if files is not None:
            if not self.file_ownership or not parent or role == 'verifier':
                raise PolicyDenied('File assignments require a parent producer and program workflow')
            self.file_ownership.validate_assignment(parent, files)
            if files and not {'write_file', 'edit_file'}.intersection(selected):
                raise PolicyDenied('Recipient has no file writing tools')
        budget = budget or {}
        if not isinstance(budget, dict) or set(budget) - {"max_tokens", "max_external_cost"}:
            raise ValueError("Child budget accepts max_tokens and max_external_cost only")
        agent = Agent(identifier("agent"), self.id, parent.id if parent else None,
                      text(objective, "objective"), role, depth, selected, copy.deepcopy(snapshot or {}),
                      verification_target=verification_target, fixed_worker_number=fixed_worker_number)
        agent.display_name = role_label(role, 1 + sum(a.role == role for a in self.agents.values()))
        self.ledger.add(agent.id, agent.parent_id, budget.get("max_tokens"), budget.get("max_external_cost"))
        self.ledger.accounts[agent.id].worker_branch = bool(parent and parent.role == 'lead'
                                                            and role in {'worker', 'synthesizer'})
        self.agents[agent.id] = agent
        self.mailboxes[agent.id] = []
        self._save_agent(agent, "AGENT_SPAWNED" if parent else "AGENT_STARTED")
        if files is not None:
            self.file_ownership.assign(parent, agent.id, files)
        self.runners[agent.id] = asyncio.create_task(self._run_agent(agent), name=agent.id)
        return agent

    def agent_names(self):
        return agent_names({'id': a.id, 'role': a.role, 'display_name': a.display_name} for a in self.agents.values())

    def _visible_agents(self, agent):
        if not self.task.features.agent_visibility:
            return []
        names = self.agent_names()
        rows = [{"id": a.id, "display_name": names[a.id], "parent_id": a.parent_id, "objective": a.objective,
                 "role": a.role, "status": a.status, "tools": list(a.tools), "summary": a.summary}
                for a in self.agents.values()]
        return [visible for row in rows if (visible := self.communication.roster_row(agent, row)) is not None]

    def _context(self, agent, *, deliver_messages=True, focused=True):
        self.communication.validate_host()
        self.work_ledger.sync()
        messages = self.mailboxes[agent.id][:50]
        if deliver_messages:
            del self.mailboxes[agent.id][:50]
        if messages and deliver_messages:
            self.emit("MESSAGES_DELIVERED", {"ids": [m["id"] for m in messages]}, agent)
        artifacts = self.store.records(self.id, "artifact")
        # Fresh verifier contexts do not automatically include producer history,
        # other reviews, producer messages, or unrelated workspace records.
        if self.communication.config:
            artifacts = [a for a in artifacts if self.communication.record_visible(agent, a, artifact=True)]
        elif agent.role == "verifier":
            artifacts = [a for a in artifacts if a["author"] == agent.id or a["id"] == agent.verification_target]
        elif not self.task.features.shared_workspace:
            artifacts = [a for a in artifacts if a["author"] == agent.id]
        delivered = {id_ for e in self.store.events(self.id) if e['agent_id'] == agent.id
                     and e['event_type'] == 'MESSAGES_DELIVERED' for id_ in e['payload']['ids']}
        retained = [m for m in self.store.records(self.id, 'message') if m['to'] == agent.id and m['id'] in delivered]
        recent_messages = [{**m, 'message': m['message'][:1000], 'artifact_refs': m['artifact_refs'][:10],
                            'truncated': len(m['message']) > 1000 or len(m['artifact_refs']) > 10}
                           for m in retained[-10:]] if agent.role != 'verifier' else []
        names = self.agent_names()
        def named_message(message):
            return {**message, **{key + '_display_name': names.get(message[key], message[key])
                                  for key in ('from', 'to') if key in message}}
        context = {"task": {"id": self.id, "objective": self.task.objective,
                         "acceptance_criteria": list(self.task.acceptance_criteria), "constraints": list(self.task.constraints),
                         "context": copy.deepcopy(self.task.context), "require_verification": self.task.require_verification},
                "features": asdict(self.task.features),
                "agent": {"id": agent.id, "display_name": names[agent.id], "parent_id": agent.parent_id, "objective": agent.objective,
                          "role": agent.role, "step": agent.steps, "verification_target": agent.verification_target},
                "snapshot": copy.deepcopy(agent.snapshot), "messages": [named_message(m) for m in messages],
                "recent_messages": [named_message(m) for m in recent_messages],
                "identity_note": f"You are {names[agent.id]} ({agent.id}). Use exact display_name labels when referring to yourself or other agents in prose, "
                    "not relative phrases such as 'the second worker'. Use the corresponding opaque IDs in action arguments. "
                    "Workers submit their own contributions; the Lead combines the completed submissions. A wait can return on a message, "
                    "visible solver artifact or agent completion; verifier-only waits await reviewer termination. Inspect wake_reason and formal verification_status; notes are not a verdict.",
                "older_message_count": max(0, len(retained) - 10) if agent.role != 'verifier' else 0,
                "host_workflow": self.context_provider(agent) if self.context_provider else {},
                "research_workflow": research_workflow(self, agent),
                "validation_requirements": requirements(self.task),
                "execution_evidence": [{"event_id": e['event_id'], "tool": e['payload']['tool'],
                    "success": e['payload']['result'].get('success'),
                    "snapshot_sha256": e['payload']['result'].get('snapshot_sha256')}
                    for e in self.store.events(self.id) if e['agent_id'] == agent.id
                    and e['event_type'] == 'TOOL_COMPLETED' and e['payload'].get('tool') in {'run_check', 'run_tests', 'run_python'}
                    and isinstance(e['payload'].get('result'), dict)][-50:],
                "last_result": copy.deepcopy(agent.last_result), "recent_history": copy.deepcopy(agent.history[-8:]),
                "coordination_note": "agents, verification_status and budget describe current state. Historical wait results, messages and stop reasons may be superseded. A review's evidence artifacts are not automatically final deliverables.",
                "agents": self._visible_agents(agent) if agent.role != "verifier" else [],
                "artifact_index": [{**{k: a[k] for k in ("id", "type", "title", "author", "objective")},
                                    'author_display_name': names.get(a['author'], a['author'])} for a in artifacts[-50:]],
                # Never expose other reviewers' findings to a fresh verifier.
                "verification_status": [self._review_status(a["id"]) for a in artifacts[-50:]] if agent.role != "verifier" else [],
                "budget": {"remaining_tokens": self.ledger.remaining(agent.id)[0],
                           "remaining_cost": self.ledger.remaining(agent.id)[1],
                           "remaining_agent_slots": self.task.budget.max_agents - len(self.agents),
                           "remaining_tool_calls": self.task.budget.max_tool_calls - self.ledger.tool_calls,
                           "remaining_agent_turns": self.task.budget.max_steps_per_agent - agent.turns_used,
                           "remaining_seconds": max(0, self.task.budget.max_wall_time - (time.monotonic() - self.started))},
                "tools": self.tools.describe(agent.tools)}
        briefs = [{'worker': b.worker, 'text': b.text} for b in self.task.worker_briefs
                  if (agent.role == 'worker' and agent.fixed_worker_number == b.worker)
                  or (agent.role == 'verifier' and b.share_with_verifiers)]
        if agent.role == 'lead' and self.task.require_verification:
            context['budget']['review_slot_plan'] = self.admission.review_plan()
        if self.ledger.completion_reserve_percent and agent.role == 'lead':
            pool_tokens, pool_cost = self.ledger.worker_remaining()
            root_tokens, root_cost = self.ledger.remaining(agent.id)
            workers = (self.admission.config.worker_slots if self.admission.config else
                       len(self.task.fixed_subtasks) if self.task.features.mode == 'fixed' else
                       self.task.budget.max_agents - 1 - int(self.task.require_verification))
            finished = sum(a.status == 'completed' and a.role in {'worker', 'synthesizer'}
                           for a in self.agents.values())
            shares = max(1, workers - finished)
            context['budget']['worker_plan'] = {
                'completion_reserve_percent': self.ledger.completion_reserve_percent,
                'suggested_tokens_per_worker': max(0, min(root_tokens, pool_tokens)) // shares,
                'suggested_cost_per_worker': round(max(0, min(root_cost, pool_cost)) / shares, 8),
                'basis': 'Equal share of available worker tokens and cost across unfinished planned slots. '
                         'Workers share the pool; actual context and output sizes determine admission.'}
        if briefs:
            context['task']['worker_briefs'] = briefs
        if self.candidate_checks.contract:
            context['candidate_checks'] = self.candidate_checks.context(agent)
            if agent.id == self.root_id and self.candidate_checks.contract.completed_attempts_required:
                candidates = [a['id'] for a in artifacts if a['author'] == agent.id
                              and a['type'] == self.candidate_checks.contract.deliverable_type]
                context['candidate_checks']['synthesis_readiness'] = self.exploration.review_readiness(candidates[-1:])
        if agent.id == self.root_id and self.task.require_verification:
            own = [a for a in artifacts if a['author'] == agent.id]
            context['finalization'] = {
                'reviewed_candidates': [{'artifact_id': a['id'], 'title': a['title']} for a in own if self._verified(a['id'])],
                'instruction': 'Passing reviews apply to these exact immutable candidates, not new revisions. '
                    'Choose an existing reviewed candidate only if it still meets the objective; then complete_agent with its ID. '
                    'Do not republish just to finalize. If a substantive correction is needed, publish and review the new revision; '
                    'never discard a necessary fix just to reuse an approval. Host acceptance and all completion checks still apply.'}
        if self.admission.config:
            context['organization_admission'] = self.admission.context()
        if self.communication.config:
            context['communication_policy'] = self.communication.context()
        if self.exploration.config:
            context['exploration'] = self.exploration.context(agent)
        if self.work_ledger.enabled and agent.role != 'verifier':
            context['work_progress'] = self.work_ledger.context(agent)
        recovery = self.lead_recovery.context(agent)
        if recovery is not None:
            context['lead_recovery'] = recovery
            actions = self.recovery_actions.context(agent)
            if actions is not None:
                recovery['actions'] = actions
                recovery['instruction'] = actions['instruction']
                closure = recovery['current_decision'].get('closure')
                if closure:
                    closure['action'] = 'finish_followup'
                    closure['instruction'] = 'Call finish_followup with decision_id, outcome, summary and evidence. Host adds the decision citation; findings still require new own evidence.'
                correction = (context.get('candidate_checks') or {}).get('correction_policy')
                if correction:
                    correction['instruction'] = 'Use submit_candidate with actual revised content and repair details. Host records the correction plan and checks the candidate in that single action.'
                    correction['current_decision']['instruction'] = ('For a failed own candidate, supply repair={check_id, diagnosis, change, expected_result} '
                        'with its source_check_id and the actual NEW content_json in submit_candidate. Never submit the plan as the candidate. '
                        'Existing correction limits apply; preserve evidence and close honestly if exhausted.')
        context['recovery_state'] = {}
        if agent.id in self._resumed_agents:
            context['recovery_state'] = {
                'current_agent_status':agent.status,
                'lifetime_agent_limit':self.task.budget.max_agents,
                'agents_created':len(self.agents),
                'remaining_agent_slots':context['budget']['remaining_agent_slots'],
                'remaining_cost':context['budget']['remaining_cost'],
                'remaining_tokens':context['budget']['remaining_tokens'],
                'remaining_turns':context['budget']['remaining_agent_turns'],
                'verification_enabled':self.task.features.verification and self.task.features.mode != 'single',
                'changed_limits':copy.deepcopy(self._resume_limit_changes),
                'instruction':'These are CURRENT host values, refreshed each turn. History marked before_continuation '
                    'records a prior session. Its capacity errors and report_blocker statements do not establish current '
                    'exhaustion. A model-authored blocker is not a host capacity check. Use current limits to reassess '
                    'the next action; positive slots do not guarantee affordability, permissions or review readiness. '
                    'Prior failed reviews remain binding for their artifacts. Do not replay completed actions.'}
        if deliver_messages:
            self.peer_waits.observed_context(agent)
        return focus_artifact_context(focus_research_context(focus_worker_context(focus_verifier_context(context)))) if focused else context

    def _read_context(self, agent, sections):
        if (not isinstance(sections, list) or not sections or len(sections) > len(CONTEXT_SECTIONS)
                or any(not isinstance(s, str) or s not in CONTEXT_SECTIONS for s in sections)
                or len(set(sections)) != len(sections)):
            raise ValueError('sections must be a nonempty distinct list from: ' + ', '.join(CONTEXT_SECTIONS))
        # Reuse the same role/feature filters. Never read another agent's context
        # or consume/acknowledge messages during this metadata retrieval.
        context = self._context(agent, deliver_messages=False, focused=False)
        return {name: context.get(name, {}) if name in ('work_progress', 'lead_recovery') else context[name] for name in sections}

    def _settle(self, *args, **kwargs):
        try:
            return self.ledger.settle(*args, **kwargs)
        finally:
            # Wake waiters even when actual usage exceeded the reservation.
            self._budget_changed.set()

    async def _prepare_model_call(self, agent, recovery_feedback, recovery_messages):
        messages = list(recovery_messages)
        while True:
            if self._halt.is_set() or self.ledger.overrun:
                raise BudgetExceeded("Task halted at a budget boundary")
            context = self._context(agent)
            messages.extend(context['messages'])
            context['messages'] = list(messages)
            self._pending_messages[agent.id] = list(messages)
            if recovery_feedback:
                context['protocol_recovery'] = recovery_feedback
            estimate = self.provider.estimate(context, self.task.budget.max_output_tokens)
            if not isinstance(estimate, Usage):
                raise ProviderError("Provider estimate must return Usage")
            try:
                reservation = self.ledger.reserve(agent.id, estimate.tokens, estimate.cost)
                return context, estimate, reservation
            except BudgetExceeded as exc:
                if not self.ledger.blocked_by_reservations(agent.id, estimate.tokens, estimate.cost):
                    self.emit('MODEL_BUDGET_BLOCKED', {'reason': str(exc), **exc.diagnostics}, agent)
                    raise
            # No await between failed admission and clearing: settlement cannot
            # be missed on the controller's single event loop. The task deadline
            # and cancellation still bound this wait. It spends no model turn.
            self._budget_changed.clear()
            self.emit('MODEL_BUDGET_WAIT', {'reason': 'Waiting for in-flight usage to settle',
                                          'requested_tokens': estimate.tokens,
                                          'requested_cost': estimate.cost}, agent)
            async with self.admission.suspended(agent):
                await self._budget_changed.wait()
                self.emit('MODEL_BUDGET_READY', {}, agent)
            # Rebuild context and estimate before trying again: workers/reviewers
            # may have finished or sent messages while this agent was waiting.

    async def _run_agent(self, agent):
        agent.status = "running"
        self._save_agent(agent, "AGENT_RUNNING")
        recovery_attempt = 0
        recovery_feedback = None
        recovery_messages = self._pending_messages.get(agent.id, [])
        try:
            for step in range(agent.turns_used, self.task.budget.max_steps_per_agent):
                async with self.admission.turn(agent):
                    if self._halt.is_set() or self.ledger.overrun:
                        raise BudgetExceeded("Task halted at a budget boundary")
                    agent.steps = step
                    output_limit = self.task.budget.max_output_tokens
                    context, estimate, reservation = await self._prepare_model_call(agent, recovery_feedback, recovery_messages)
                    self.emit("MODEL_REQUESTED", {"reserved_tokens": estimate.tokens, "reserved_cost": estimate.cost,
                                                   "recovery_attempt": recovery_attempt,
                                                   "context_profile": context.get('context_profile', {})}, agent)
                    agent.turns_used += 1
                    try:
                        decision = await self.provider.next(copy.deepcopy(context), output_limit)
                    except BaseException as exc:
                        usage = exc.usage if isinstance(exc, ProviderError) else None
                        self.emit("MODEL_FAILED", {"error_type": type(exc).__name__, "usage_uncertain": usage is None,
                                                   "message": exc.safe_message if isinstance(exc, ProviderError) else "Provider request interrupted or failed",
                                                   "diagnostics": exc.diagnostics if isinstance(exc, ProviderError) else {},
                                                   "recovery_attempt": recovery_attempt}, agent,
                                  token_cost=usage.tokens if usage else estimate.tokens, tool_cost=usage.cost if usage else estimate.cost)
                        self._settle(reservation, usage.tokens if usage else estimate.tokens,
                                           usage.cost if usage else estimate.cost, uncertain=usage is None)
                        if (isinstance(exc, ProviderError) and exc.retryable and usage is not None
                                and recovery_attempt < self.task.budget.max_action_retries
                                and step + 1 < self.task.budget.max_steps_per_agent):
                            recovery_attempt += 1
                            recovery_messages = context["messages"]
                            recovery_feedback = {
                                "instruction": "The previous response was rejected before any action executed. Return one concise valid action envelope. Do not repeat already completed actions in recent_history.",
                                "attempt": recovery_attempt, "diagnostics": exc.diagnostics,
                            }
                            self.emit("MODEL_RECOVERY_SCHEDULED", {"attempt": recovery_attempt}, agent)
                            continue  # Next iteration must reserve again; no dispatch on failure.
                        raise
                    if not isinstance(decision, Decision) or not isinstance(decision.usage, Usage):
                        self._settle(reservation, estimate.tokens, estimate.cost, uncertain=True)
                        raise ProviderError("Provider must return Decision with validated Usage")
                    self.emit("MODEL_COMPLETED", {"action": decision.action, "cost": decision.usage.cost,
                                                  "usage": asdict(decision.usage), "diagnostics": decision.diagnostics,
                                                  "recovery_attempt": recovery_attempt}, agent,
                              token_cost=decision.usage.tokens)
                    self._settle(reservation, decision.usage.tokens, decision.usage.cost)
                    recovery_attempt = 0
                    recovery_feedback = None
                    recovery_messages = []
                    try:
                        result = await self.dispatch(agent, decision.action, copy.deepcopy(decision.arguments))
                    except (ValueError, TypeError, KeyError, PolicyDenied) as exc:
                        result = {"error": str(exc), "error_type": type(exc).__name__}
                        from .diagnostics import CompletionDenied
                        if isinstance(exc, CompletionDenied):
                            result['error_type'] = 'PolicyDenied'  # Preserve existing action-error consumers.
                        if isinstance(exc, VerificationRequired):
                            result["verification_required"] = exc.targets
                        if isinstance(exc, PolicyDenied):
                            from .diagnostics import diagnose_block
                            result['diagnosis'] = diagnose_block(self, agent, decision.action, decision.arguments, exc)
                        self.emit("POLICY_BLOCKED" if isinstance(exc, PolicyDenied) else "ACTION_REJECTED", result, agent)
                    agent.last_result = result
                    # Keep exact arguments only for the most recent call so adapters
                    # can present a real call/output pair without duplicating old code.
                    for previous in agent.history:
                        previous.pop("arguments", None)
                    entry = {"action": decision.action, "arguments": copy.deepcopy(decision.arguments), "result": result}
                    if decision.action == "call_tool":
                        entry["tool"] = decision.arguments.get("name")
                        tool_arguments = decision.arguments.get("arguments")
                        entry["path"] = tool_arguments.get("path") if isinstance(tool_arguments, dict) else None
                    agent.history.append(entry)
                    agent.history = agent.history[-8:]
                    self._pending_messages[agent.id] = []
                    if self.action_observer and agent.status not in TERMINAL:
                        reason = self.action_observer(agent, decision.action, decision.arguments, result)
                        if reason:
                            agent.status, agent.summary = 'blocked', reason
                            self._save_agent(agent, 'AGENT_STALLED')
                            if agent.id == self.root_id:
                                self._pause_requested = True
                            elif agent.role != 'verifier' and self.agents[agent.parent_id].status not in TERMINAL:
                                self._notify_parent(agent, reason, type='BLOCKER', priority='high')
                    if agent.status in TERMINAL:
                        return
                    await asyncio.sleep(0)  # Fairness for providers that return synchronously.
            raise BudgetExceeded("Agent step limit reached; no unbounded polling/retries")
        except asyncio.CancelledError:
            agent.status = "paused" if self._pause_requested else "cancelled"
            agent.summary = "Paused by task controller" if self._pause_requested else "Cancelled by task controller"
            self._save_agent(agent, "AGENT_PAUSED" if self._pause_requested else "AGENT_CANCELLED")
            raise
        except BudgetExceeded as exc:
            agent.status = "budget_exhausted"
            agent.summary = str(exc)
            self._save_agent(agent, "BUDGET_EXHAUSTED")
        except Exception as exc:
            agent.status = "failed"
            agent.summary = exc.safe_message if isinstance(exc, ProviderError) else f"Agent failed: {type(exc).__name__}"
            self._save_agent(agent, "AGENT_FAILED")

    async def run(self):
        if self._used:
            raise RuntimeError("Controllers are single-use")
        self.communication.validate_host()
        self._used = True
        self.started = time.monotonic() - self._elapsed_before
        if self._resuming:
            self.emit('TASK_RESUMED', {'task': asdict(self.task), 'elapsed_before': self._elapsed_before})
        else:
            self.emit("TASK_STARTED", asdict(self.task))
        from .run_manifest import session_configuration
        self.emit('SESSION_CONFIGURED', session_configuration(self))
        if self._resuming:
            root = self.agents[self.root_id]
            # Publish the whole restored roster before any model request. Restore
            # itself is read-only because the dashboard also uses it for preflight.
            for agent in self.agents.values():
                if agent.status == 'pending':
                    self._save_agent(agent, 'AGENT_RESUMED')
            async def finished():
                return
            for agent in self.agents.values():
                self.runners[agent.id] = asyncio.create_task(self._run_agent(agent) if agent.status == 'pending' else finished())
        else:
            root = self._new_agent(self.task.objective, role="lead")
            self.root_id = root.id
        try:
            if not self._resuming and self.task.features.mode == "fixed":
                assignments = self.task.context.get('fixed_file_assignments')
                objectives = ([self.task.objective] * self.exploration.config.workers
                              if self.exploration.config else self.task.fixed_subtasks)
                for index, objective in enumerate(objectives):
                    snapshot = {"task": self.task.objective}
                    if self.exploration.config:
                        snapshot['exploration'] = self.exploration.assignment(index)
                    worker = self._new_agent(objective, root, snapshot=snapshot, fixed_worker_number=index + 1,
                                             files=assignments[index] if assignments is not None else None)
                    if self.exploration.config:
                        self.emit('EXPLORATION_ASSIGNED', {'agent_id': worker.id, **snapshot['exploration']}, worker)
            await asyncio.wait_for(asyncio.shield(self.runners[root.id]), timeout=max(0, self.task.budget.max_wall_time - self._elapsed_before))
            if root.status == 'budget_exhausted':
                self._pause_requested = True
        except asyncio.TimeoutError:
            self._pause_requested = True
            self.emit("BUDGET_EXHAUSTED", {"reason": "wall time"})
        except asyncio.CancelledError:
            if not self._stop_requested and not self._pause_requested:
                raise
        except (ValueError, PolicyDenied, BudgetExceeded) as exc:
            self.emit("TASK_SETUP_FAILED", {"reason": str(exc)})
        finally:
            self._halt.set()
            for runner in self.runners.values():
                if not runner.done():
                    runner.cancel()
            await asyncio.gather(*self.runners.values(), return_exceptions=True)
            for agent in self.agents.values():
                if agent.status not in TERMINAL:
                    agent.status = "paused" if self._pause_requested else "cancelled"
                    agent.summary = "Paused before execution" if self._pause_requested else "Cancelled before execution"
                    self._save_agent(agent, "AGENT_PAUSED" if self._pause_requested else "AGENT_CANCELLED")
        artifacts = self.store.records(self.id, "artifact")
        reports = self.store.records(self.id, "verification")
        final = self.final or {}
        events = self.store.events(self.id)
        costs = self.ledger.totals(root.id)
        costs["model_cost"] = round(sum(e["payload"].get("cost", 0) if e["event_type"] == "MODEL_COMPLETED" else e["tool_cost"]
                                        for e in events if e["event_type"] in {"MODEL_COMPLETED", "MODEL_FAILED"}), 8)
        costs["tool_cost"] = round(sum(e["tool_cost"] for e in events if e["event_type"] == "TOOL_CALLED"), 8)
        status = "completed" if self.final else ("paused" if self._pause_requested else "cancelled" if self._stop_requested else "blocked" if root.status == "blocked" else "failed" if root.status == "failed" else "partial")
        verified = bool(final) and bool(final.get("artifacts")) and all(self._verified(id_) for id_ in final["artifacts"])
        result = TaskResult(self.id, status,
                            {"summary": final.get("summary", "Stopped by user" if self._stop_requested else root.summary or "Task stopped before acceptance"),
                             "artifacts": [a for a in artifacts if a["id"] in final.get("artifacts", [])] if final else artifacts},
                            verified, final.get("confidence"), final.get("artifacts", []),
                            final.get("unresolved", []) if final else [a.summary for a in self.agents.values() if a.status != "completed" and a.summary],
                            len(self.agents), costs, time.monotonic() - self.started, reports)
        self.store.put(self.id, "result", {"id": self.id, **result.to_dict()}, "TASK_COMPLETED")
        from .continuation import save_checkpoint
        save_checkpoint(self, result)
        return result

    def _artifact(self, artifact_id):
        return self.store.get(self.id, "artifact", artifact_id)

    def _evidence(self, values, agent=None):
        for id_ in strings(values, "evidence"):
            artifact = self._artifact(id_)
            if agent is not None:
                self.communication.require_artifact(agent, artifact)
        return values

    def _verified(self, artifact_id):
        artifact = self._artifact(artifact_id)
        reports = [r for r in self.store.records(self.id, "verification") if r["artifact_id"] == artifact_id]
        return bool(reports) and all(r["verdict"] == "passed" and r["author"] != artifact["author"]
                                    and report_covers_contract(self.task, r) for r in reports)

    def _review_status(self, artifact_id):
        """Host-derived state for one immutable artifact, not its title or siblings."""
        reports = [r for r in self.store.records(self.id, "verification") if r["artifact_id"] == artifact_id]
        pending = [a.id for a in self.agents.values() if a.verification_target == artifact_id and a.status not in TERMINAL]
        suspended = [a.id for a in self.agents.values() if a.verification_target == artifact_id and a.status in {'paused', 'budget_exhausted'}]
        state = "passed" if self._verified(artifact_id) else "failed" if any(r["verdict"] == "failed" for r in reports) else "unresolved" if reports else "pending" if pending else "paused" if suspended else "unreviewed"
        if state in {"failed", "unresolved"}:
            next_action = {"action": "publish_artifact", "instruction": "Read these findings, correct the candidate, publish a NEW artifact, then request_verification using its returned ID. Do not resubmit the rejected ID."}
        elif pending:
            next_action = {"action": "wait", "agent_ids": pending}
        elif state == 'paused':
            next_action = {'host_action': 'continue_run', 'agent_ids': suspended,
                           'instruction': 'Continue the saved run with sufficient total limits. Do not spend a new lifetime slot replacing this paused verifier.'}
        elif state == "unreviewed":
            next_action = {"action": "request_verification", "artifact_id": artifact_id}
        elif state == 'passed':
            next_action = {'action': 'complete_agent', 'artifacts': [artifact_id],
                           'instruction': 'If this is your intended final deliverable and other completion requirements are met, select this exact reviewed ID. Do not republish merely to finalize: a new revision needs its own review. A passing review does not waive host acceptance or other completion checks.'}
        else:
            next_action = None
        artifact = self._artifact(artifact_id)
        author = self.agents.get(artifact['author'])
        evidence_for = author.verification_target if author and author.role == 'verifier' else None
        if evidence_for and state == 'unreviewed':
            next_action = {'action': 'read_workspace', 'query': evidence_for,
                           'instruction': 'This artifact was produced by a verifier. Inspect its reviewed candidate and choose your final deliverable explicitly. Reviewing these notes is only needed if you intend to deliver the notes themselves.'}
        return {"artifact_id": artifact_id, "status": state, "active_verifier_ids": pending,
                'paused_verifier_ids': suspended, 'review_evidence_for': evidence_for,
                "reports": [{"id": r["id"], "verdict": r["verdict"], "findings": [f[:1000] for f in r["findings"][:8]],
                             "findings_truncated": len(r["findings"]) > 8 or any(len(f) > 1000 for f in r["findings"]),
                             "evidence": r["evidence"], "criterion_checks": r.get('criterion_checks', [])} for r in reports], "next_action": next_action}

    def _peer_allowed(self, sender, recipient):
        if self.communication.config:
            return self.communication.message_allowed(sender, recipient)
        return (self.task.features.peer_messaging and self.task.features.mode != "fixed") or sender.parent_id == recipient.id or recipient.parent_id == sender.id

    def _prepare_message(self, agent, recipient_id, message, type="FYI", priority="normal", artifact_refs=None):
        if recipient_id not in self.agents:
            raise ValueError("Unknown recipient")
        recipient = self.agents[recipient_id]
        if recipient.status in TERMINAL:
            raise PolicyDenied("Recipient has already stopped")
        if recipient.role == "verifier" or agent.role == "verifier":
            raise PolicyDenied("Verifier evidence is isolated from persuasive peer messages")
        if not self._peer_allowed(agent, recipient):
            raise PolicyDenied("Message route is denied by the communication policy" if self.communication.config else "Peer messaging is disabled; parent/child messages remain available")
        if type not in {"FYI", "QUESTION", "REQUEST", "CONTRADICTION", "BLOCKER", "HANDOFF"} or priority not in {"normal", "high"}:
            raise ValueError("Invalid message type or priority")
        if len(self.mailboxes[recipient_id]) >= 100:
            raise PolicyDenied("Recipient mailbox is full")
        record = {"id": identifier("message"), "from": agent.id, "to": recipient_id,
                  "message": text(message, "message", 8000), "type": type, "priority": priority,
                  "artifact_refs": self._evidence(artifact_refs or [], agent)}
        return record

    def _deliver_message(self, agent, record):
        recipient_id = record['to']
        self.store.put(self.id, "message", record, "MESSAGE_SENT", agent.id)
        if record['priority'] == "high":
            self.mailboxes[recipient_id].insert(0, record)
        else:
            self.mailboxes[recipient_id].append(record)
        self.peer_waits.message_arrived(recipient_id)
        return record

    def _send(self, agent, recipient_id, message, type="FYI", priority="normal", artifact_refs=None):
        record = self._prepare_message(agent, recipient_id, message, type, priority, artifact_refs)
        self.communication.admit_messages([record])
        return self._deliver_message(agent, record)

    def _notify_parent(self, agent, message, **kwargs):
        try:
            return self._send(agent, agent.parent_id, message, **kwargs)
        except PolicyDenied as exc:
            if not self.communication.config:
                raise
            # The authoritative handoff/status is recorded even if delivery is capped.
            self.emit('NOTIFICATION_SUPPRESSED', {'reason': str(exc)}, agent)
            return None

    async def dispatch(self, agent, action, args):
        self.communication.validate_host()
        if not isinstance(args, dict) or len(canonical(args).encode()) > 100_000:
            raise ValueError("Action arguments must be an object under 100 KB")
        handlers = {"publish_artifact": self._publish, "spawn_agent": self._spawn,
                    "check_candidate": self.candidate_checks.check,
                    "request_verification": self._verify, "verification_report": self._report,
                    "read_workspace": self._read, "query_agents": self._query,
                    "read_message": self._read_message, "read_context": self._read_context,
                    "read_artifacts": self._read_artifacts,
                    "message_agent": self._message, "broadcast": self._broadcast,
                    "create_claim": self._claim, "resolve_claim": self._resolve,
                    "complete_agent": self._complete, "report_blocker": self._block,
                    "wait": self._wait, "cancel_agent": self._cancel, "call_tool": self._tool,
                    "record_repairs": self._record_repairs, "assign_files": self._assign_files,
                    "publish_program": self._publish_program, "complete_program": self._complete_program,
                    "read_worker_test": self._read_worker_test, "review_test_change": self._review_test_change}
        from .recovery_actions import ACTIONS as RECOVERY_ACTIONS
        handlers.update({name: getattr(self.recovery_actions, name) for name in RECOVERY_ACTIONS})
        if action not in handlers:
            raise ValueError(f"Unknown action: {action}")
        self.emit("ACTION_REQUESTED", {"action": action}, agent)
        observed_before = len(self.store.events(self.id)) if self.recovery_actions.enabled(agent) else 0
        succeeded = False
        try:
            self.recovery_actions.before(agent, action, args)
            self.lead_recovery.before_action(agent, action, args)
            value = handlers[action](agent, **args)
            result = await value if inspect.isawaitable(value) else value
            succeeded = True
            return result
        finally:
            self.recovery_actions.after(agent, action, args, observed_before, succeeded)
            self.work_ledger.sync()

    def _publish_program(self, agent, title, summary):
        if self.program_delivery is None:
            raise PolicyDenied('Program publication requires host-enabled Python program mode')
        return self.program_delivery.publish(agent, title, summary)

    def _read_worker_test(self, agent, baseline_id, path, offset=0, limit=8000):
        if not self.program_delivery:
            raise PolicyDenied('Preserved worker tests require Python program mode')
        return self.program_delivery.program.worker_regressions.read(agent, baseline_id, path, offset, limit)

    def _review_test_change(self, agent, baseline_id, rationale, evidence):
        if not self.program_delivery:
            raise PolicyDenied('Worker test decisions require Python program mode')
        return self.program_delivery.program.worker_regressions.review_change(agent, baseline_id, rationale, evidence)

    async def _complete_program(self, agent, artifact_id, summary):
        if self.program_delivery is None:
            raise PolicyDenied('Program completion requires host-enabled Python program mode')
        return await self.program_delivery.complete(agent, artifact_id, summary)

    def _record_repairs(self, agent, artifact_id, verification_id, repairs):
        if self.repair_workflow is None:
            raise PolicyDenied('Repair checklists require host-enabled Python program mode')
        return self.repair_workflow.record(agent, artifact_id, verification_id, repairs)

    def _assign_files(self, agent, agent_id, files):
        if self.file_ownership is None:
            raise PolicyDenied('File assignments require host-enabled program mode')
        return self.file_ownership.assign(agent, agent_id, files)

    def _publish(self, agent, type, title, content, evidence=None, confidence=None, objective=None):
        validate_confidence(confidence)
        if self.communication.config and type == 'claim_review':
            content = self.communication.prepare_claim_review(agent, content)
        from .research import prepare_artifact
        content = prepare_artifact(self, agent, type, content)
        if len(canonical(content).encode()) > 64_000:
            raise ValueError("Artifact content exceeds 64 KB")
        evidence = self._evidence(evidence or [], agent)
        self.candidate_checks.corrections.publication(agent, type, content, evidence)
        previous = self.lead_recovery.prepare(agent, type, content, evidence)
        if previous is not None:
            return previous
        if self.exploration.investigations.enabled and type == 'investigation_report':
            self.exploration.investigations.validate_report(agent, content, evidence)
        exploration_inputs = self.exploration.publication_inputs(agent, type)
        if exploration_inputs:
            evidence = list(dict.fromkeys([*evidence, *exploration_inputs]))
        artifact = {"id": identifier("artifact"), "author": agent.id, "type": text(type, "type", 80),
                    "title": text(title, "title", 300), "content": content, "confidence": confidence,
                    "evidence": self._evidence(evidence, agent), "objective": text(objective or agent.objective, "objective")}
        if exploration_inputs:
            artifact['exploration_inputs'] = exploration_inputs  # Provenance only, never a claim of inspection.
        saved = self.store.put(self.id, "artifact", artifact, "ARTIFACT_CREATED", agent.id)
        self.lead_recovery.after_publication(agent, saved)
        self.work_ledger.sync()
        self.peer_waits.artifact_published(saved)
        return saved

    def _spawn(self, agent, objective, metadata, context_mode="fork", role="worker", tools=None,
               budget=None, snapshot=None, duplication_mode="prohibited", files=None):
        text(objective, "objective")
        if self.task.features.mode != "adaptive" or agent.role == "verifier":
            raise PolicyDenied("Spawning is unavailable in this mode/role")
        if (not self.admission.config and self.repair_workflow and self.task.require_verification
                and self.task.budget.max_agents - len(self.agents) <= 1):
            raise PolicyDenied('The last lifetime slot is reserved for independent verification. '
                               'Finish directly or use active workers; increasing limits requires host continuation.')
        if role not in {"worker", "synthesizer"} or context_mode not in {"fork", "fresh"} or duplication_mode not in {"prohibited", "independent_validation"}:
            raise ValueError("Invalid spawn option")
        if not isinstance(metadata, dict):
            raise ValueError("Structured spawn metadata is required")
        for key in ("reason_for_spawn", "success_condition", "dependency", "existing_agent_overlap"):
            text(metadata.get(key), key, 2000)
        values = []
        for key in ("independence", "expected_information_gain", "task_size", "uncertainty", "coordination_cost", "execution_cost"):
            value = metadata.get(key)
            if validate_confidence(value) is None:
                raise ValueError(f"Missing spawn score: {key}")
            values.append(value)
        score = values[0] * values[1] * values[2] * values[3] - values[4] - values[5]
        self.emit("SPAWN_DECISION", {"objective": objective, "metadata": metadata, "score": score, "duplication_mode": duplication_mode}, agent)
        if score <= 0:
            raise PolicyDenied("Expected benefit does not exceed coordination/execution cost")
        overlap = [a.id for a in self.agents.values() if normalized(a.objective) == normalized(objective) and a.status not in {"failed", "cancelled", "blocked", "budget_exhausted"}]
        existing = [a["id"] for a in self.store.records(self.id, "artifact") if normalized(a["objective"]) == normalized(objective)]
        if (overlap or existing) and duplication_mode != "independent_validation":
            self.emit("DUPLICATE_PREVENTED", {"agents": overlap, "artifacts": existing}, agent)
            return {"reused": True, "agent_ids": overlap, "artifact_ids": existing}
        inherited = {}
        if context_mode == "fork" and self.task.features.context_forking:
            snapshot = snapshot or {}
            if not isinstance(snapshot, dict) or set(snapshot) - {"known_facts", "assumptions", "relevant_artifacts", "unresolved_questions", "recent_parent_state"}:
                raise ValueError("Invalid fork snapshot fields")
            self._evidence(snapshot.get("relevant_artifacts", []), agent)
            if len(canonical(snapshot).encode()) > 16_000:
                raise ValueError("Fork snapshot exceeds 16 KB")
            inherited = {"task": self.task.objective, "subtask": objective, **snapshot}
        child = self._new_agent(objective, agent, role, inherited, tools, budget, files=files)
        return {"agent_id": child.id, "score": score}

    def _verify(self, agent, artifact_id, verification_type="independent_review"):
        if agent.role == 'verifier':
            raise PolicyDenied('You ARE the assigned verifier. Review your verification_target yourself with read_file and available test tools, publish your own evidence, then submit verification_report. Do not request another verifier; verification is enabled for your assigned review.')
        if not self.task.features.verification or self.task.features.mode == "single":
            raise PolicyDenied("Independent verification unavailable")
        if verification_type not in VERIFICATION_TYPES:
            raise ValueError("Unknown verification type")
        artifact = self._artifact(artifact_id)
        self.communication.require_artifact(agent, artifact)
        self.lead_recovery.require_deliverable([artifact_id])
        self.lead_recovery.require_closed(agent)
        from .recovery_finalization import require as require_recovery_final
        require_recovery_final(self, agent, [artifact_id])
        if self.exploration.investigations.enabled and artifact['type'] == 'investigation_report':
            raise PolicyDenied('Investigation reports account for work; request final review of a separate candidate with the reports as evidence')
        if self.communication.restricted and agent.id != self.root_id:
            raise PolicyDenied('Restricted topology reviews are requested by the lead after it can inspect the candidate')
        self.candidate_checks.require(agent, [artifact_id])
        if self.review_gate:
            allowed = self.review_gate(agent, artifact)
            if allowed is not True:
                raise PolicyDenied(allowed if isinstance(allowed, str) else "Host review prerequisites are not met")
        existing = [a for a in self.agents.values() if a.verification_target == artifact_id and a.status not in {"failed", "cancelled", "budget_exhausted", "blocked", "paused"}]
        if existing:
            return {"agent_id": existing[0].id, "reused": True, 'review_status': self._review_status(artifact_id)}
        suspended = [a for a in self.agents.values() if a.verification_target == artifact_id and a.status in {'paused', 'budget_exhausted'}]
        if suspended:
            # Budget exhaustion is a continuation boundary, not permission to
            # restart a review with a fresh account, turns or lifetime slot.
            raise BudgetExceeded('Assigned verifier is paused or budget-exhausted. Continue this saved run with sufficient total limits to resume the same reviewer.')
        reserved_final = self.admission.admit_review(agent, artifact)
        snapshot = {"artifact": artifact, "verification_type": verification_type}
        if reserved_final:
            snapshot['final_review_reserved'] = True
        verifier = self._new_agent(f"Find errors or omissions in artifact {artifact_id}: {artifact['title']}", agent,
                                  "verifier", snapshot,
                                  verification_target=artifact_id)
        self.emit("VERIFICATION_STARTED", {"artifact_id": artifact_id, "verifier_id": verifier.id,
                                            "verification_type": verification_type,
                                            **({'final_review_reserved': True} if reserved_final else {})}, agent)
        return {"agent_id": verifier.id}

    def _report(self, agent, verdict, findings, evidence, confidence=None, criterion_checks=None):
        if agent.role != "verifier" or not agent.verification_target:
            raise PolicyDenied("Only an assigned independent verifier can submit a report")
        if verdict not in {"passed", "failed", "unresolved"}:
            raise ValueError("Unknown verdict")
        strings(findings, "findings")
        own = [a['id'] for a in self.store.records(self.id, 'artifact') if a['author'] == agent.id]
        try:
            if not findings or not self._evidence(evidence, agent):
                raise ValueError('Verification requires nonempty findings and evidence')
        except ValueError as exc:
            raise ValueError(f'{exc}. evidence must cite your published artifact IDs: {own[-20:]}. '
                             'Publish independent evidence first if this list is empty. '
                             'Put execution event IDs only in tool_event_ids of execution criteria.') from None
        if not any(self._artifact(id_)["author"] == agent.id for id_ in evidence):
            own = [a["id"] for a in self.store.records(self.id, "artifact") if a["author"] == agent.id]
            raise PolicyDenied("Publish independent verification evidence; citing only the candidate is insufficient. "
                               + (f"Your published evidence IDs are {own[-20:]}; include the relevant ID(s) in verification_report.evidence."
                                  if own else "First publish_artifact with your independent checks/findings, then cite its returned ID in verification_report.evidence."))
        report = {"id": identifier("verification"), "artifact_id": agent.verification_target,
                  "author": agent.id, "verdict": verdict, "findings": findings,
                  "evidence": evidence, "confidence": validate_confidence(confidence)}
        from .web_research import validate_source_review
        validate_source_review(self, agent, verdict)
        from .research import validate_review
        research = validate_review(self, agent, verdict, evidence)
        if research is not None: report['research_checks'] = research
        if self.verification_gate:
            accepted = self.verification_gate(agent, verdict)
            if accepted is not True:
                raise PolicyDenied(accepted if isinstance(accepted, str) else "Host verification prerequisites are not met")
        report['criterion_checks'] = validate_checks(self, agent, verdict, criterion_checks, evidence)
        report['validation_contract_sha256'] = contract_hash(self.task)
        self.store.put(self.id, "verification", report, "VERIFICATION_PASSED" if verdict == "passed" else "VERIFICATION_FAILED", agent.id)
        agent.status = "completed"
        agent.summary = f"Verification {verdict}: " + "; ".join(findings)
        self._save_agent(agent, "AGENT_COMPLETED")
        return report

    def _visible_workspace_artifacts(self, agent):
        artifacts = self.store.records(self.id, "artifact")
        if self.communication.config:
            artifacts = [a for a in artifacts if self.communication.record_visible(agent, a, artifact=True)]
        elif agent.role == "verifier":
            target = self._artifact(agent.verification_target)
            allowed = {target["id"], *target["evidence"]}
            artifacts = [a for a in artifacts if a["author"] == agent.id or a["id"] in allowed]
        elif not self.task.features.shared_workspace:
            # Explicit message handoffs remain possible in this ablation.
            refs = {id_ for m in self.store.records(self.id, "message") if m["to"] == agent.id for id_ in m["artifact_refs"]}
            artifacts = [a for a in artifacts if a["author"] == agent.id or a["id"] in refs]
        return artifacts

    def _read_artifacts(self, agent, artifact_ids):
        from .artifact_protocol import read_arguments
        read_arguments({'artifact_ids': artifact_ids})
        visible = {a['id']: a for a in self._visible_workspace_artifacts(agent)}
        self.emit('ARTIFACTS_READ', {'action': 'read_artifacts',
                  'artifact_ids': [ref for ref in artifact_ids if ref in visible], 'truncated': False}, agent)
        return {'artifacts': [visible[ref] for ref in artifact_ids if ref in visible],
                'unavailable_ids': [ref for ref in artifact_ids if ref not in visible], 'truncated': False,
                'scope': 'Exact published-artifact lookup under existing visibility. Unavailable means missing or not permitted; it does not establish that a hidden artifact exists.'}

    def _read(self, agent, query="", artifact_types=None):
        if not isinstance(query, str):
            raise ValueError("query must be text")
        if artifact_types is not None:
            strings(artifact_types, "artifact_types")
        artifacts = self._visible_workspace_artifacts(agent)
        matches = [a for a in artifacts if (not artifact_types or a["type"] in artifact_types) and query.casefold() in canonical(a).casefold()]
        claims = self.store.records(self.id, "claim") if self.task.features.shared_workspace else []
        reviews = self.store.records(self.id, "verification") if agent.role != "verifier" and self.task.features.shared_workspace else []
        if self.communication.config:
            claims = [r for r in claims if self.communication.record_visible(agent, r)]
            if agent.role == 'verifier':
                claims = [self.communication.claim_view(r) for r in claims]
            visible_ids = {a['id'] for a in artifacts}
            reviews = [r for r in reviews if r['artifact_id'] in visible_ids]
        self.emit('ARTIFACTS_READ', {'action': 'read_workspace',
                  'artifact_ids': [a['id'] for a in matches[:20]], 'truncated': len(matches) > 20}, agent)
        return {"artifacts": matches[:20], "truncated": len(matches) > 20,
                "scope": "Published artifacts only, not source files. Use call_tool read_file with a saved path to inspect actual code/tests/README; list_files lists paths.",
                "claims": claims, "verification": reviews}

    def _query(self, agent, status=None, topic=None, capability=None):
        if not self.task.features.agent_visibility or agent.role == "verifier":
            raise PolicyDenied("Agent visibility unavailable")
        return [a for a in self._visible_agents(agent) if (not status or a["status"] == status)
                and (not topic or topic.casefold() in a["objective"].casefold()) and (not capability or capability in a["tools"])]

    def _message(self, agent, agent_id, message, type="FYI", priority="normal", artifact_refs=None):
        return self._send(agent, agent_id, message, type, priority, artifact_refs)

    def _read_message(self, agent, message_id):
        if agent.role == 'verifier':
            raise PolicyDenied('Verifier evidence is isolated from peer messages')
        message = self.store.get(self.id, 'message', message_id)
        if agent.id not in {message['from'], message['to']}:
            raise PolicyDenied('Only the sender or recipient can read this message')
        return message

    def _broadcast(self, agent, message, category="finding"):
        if category not in {"finding", "warning", "blocker", "decision", "question"}:
            raise ValueError("Unknown broadcast category")
        if self.communication.config and agent.role == 'verifier':
            raise PolicyDenied('Verifier evidence is isolated from messages and broadcasts')
        recipients = [a for a in self.agents.values() if a.id != agent.id and a.status not in TERMINAL and a.role != "verifier" and self._peer_allowed(agent, a)]
        if not recipients:
            self.emit("BROADCAST_NO_RECIPIENTS", {"recipient_count": 0}, agent)
            return {"recipient_count": 0, "message": "No active eligible recipients. Broadcast does not reach the human. Choose a useful task action."}
        if self.communication.config:
            records = [self._prepare_message(agent, a.id, f"[{category}] {message}", "BLOCKER" if category == "blocker" else "FYI") for a in recipients]
            self.communication.admit_messages(records)  # No partial fan-out on a policy/limit failure.
            return [self._deliver_message(agent, record) for record in records]
        return [self._send(agent, a.id, f"[{category}] {message}", "BLOCKER" if category == "blocker" else "FYI") for a in recipients]

    def _claim(self, agent, claim, evidence=None, contradictions=None, confidence=None):
        contradictions = strings(contradictions or [], "contradictions")
        others = [self.store.get(self.id, "claim", id_) for id_ in contradictions]
        if self.communication.config and any(not self.communication.record_visible(agent, r) for r in others):
            raise PolicyDenied('Contradiction refers to a claim outside your communication-policy visibility')
        record = {"id": identifier("claim"), "claim": text(claim, "claim"), "author": agent.id,
                  "confidence": validate_confidence(confidence), "status": "disputed" if others else "proposed",
                  "evidence": self._evidence(evidence or [], agent), "contradictions": contradictions}
        self.store.put(self.id, "claim", record, "CLAIM_CREATED", agent.id)
        for other in others:
            other["status"] = "disputed"
            other["contradictions"] = list(dict.fromkeys([*other["contradictions"], record["id"]]))
            self.store.put(self.id, "claim", other, "CLAIM_DISPUTED", agent.id)
        return record

    def _resolve(self, agent, claim_id, status, evidence):
        record = self.store.get(self.id, "claim", claim_id)
        if self.communication.config and not self.communication.record_visible(agent, record):
            raise PolicyDenied('Claim is outside your communication-policy visibility')
        if agent.role != "verifier" or record["author"] == agent.id:
            raise PolicyDenied("Claims require resolution by an independent verifier")
        if status not in {"supported", "rejected", "verified"} or not self._evidence(evidence, agent):
            raise ValueError("Resolution needs a supported/rejected/verified status and evidence")
        if not any(self._artifact(id_)["author"] == agent.id for id_ in evidence):
            raise PolicyDenied("Resolution requires independently produced evidence")
        record.update(status=status, resolution_evidence=evidence, resolved_by=agent.id)
        return self.store.put(self.id, "claim", record, "CLAIM_REJECTED" if status == "rejected" else "CLAIM_RESOLVED", agent.id)

    def _completion_preflight(self, agent, artifact_ids, unresolved):
        self.admission.completion_check()
        self.exploration.check_completion(agent, artifact_ids, unresolved)
        if self.exploration.investigations.enabled and any(
                self._artifact(ref)['type'] == 'investigation_report' or self._artifact(ref)['author'] != agent.id
                for ref in artifact_ids):
            raise PolicyDenied('V6 final completion requires a separate lead-authored deliverable; investigation reports are evidence, not accepted solutions')
        active = [a.id for a in self.agents.values() if a.id != agent.id and a.status not in TERMINAL]
        if active:
            raise PolicyDenied("Wait for or cancel active agents before completing")
        if not artifact_ids or unresolved:
            raise PolicyDenied("Completed tasks need final artifacts and no unresolved questions; report_blocker otherwise")
        from .research import validate_completion
        validate_completion(self, [self._artifact(id_) for id_ in artifact_ids])
        claims = {c["id"]: c for c in self.store.records(self.id, "claim")}
        disputed = [c["id"] for c in claims.values() if c["status"] == "disputed" or
                    (c["status"] != "rejected" and any(claims[id_]["status"] != "rejected" for id_ in c["contradictions"]))]
        if disputed:
            raise PolicyDenied(f"Unresolved disputed claims: {disputed}")
        required = self.task.require_verification
        preset = self.task.context.get('execution_preset') or {}
        if preset.get('name') == 'flexible' and preset.get('review') == 'optional':
            reviews = self.store.records(self.id, 'verification')
            rejected = [self._artifact(r['artifact_id']) for r in reviews if r['verdict'] != 'passed']
            if rejected:
                required = True
                for ref in artifact_ids:
                    selected = self._artifact(ref)
                    if any(canonical(old['content']) == canonical(selected['content']) for old in rejected):
                        raise PolicyDenied('Repair the rejected content and obtain fresh independent review.')
            if any(a.verification_target in artifact_ids for a in self.agents.values()):
                required = True
        if required and not all(self._verified(id_) for id_ in artifact_ids):
            raise VerificationRequired([self._review_status(id_) for id_ in artifact_ids if not self._verified(id_)])

    async def _complete(self, agent, summary, artifacts=None, unresolved=None, confidence=None):
        text(summary, "summary")
        try:
            artifact_ids = self._evidence(artifacts or [], agent)
        except ValueError as exc:
            if self.exploration.config and agent.role == 'worker':
                from .diagnostics import CompletionDenied
                raise CompletionDenied('completion_unknown_artifact',
                    'A submitted reference is not an available artifact ID. Publish your contribution and use its returned ID; filenames and invented IDs cannot be submitted.') from None
            own = [a['id'] for a in self.store.records(self.id, 'artifact') if a['author'] == agent.id]
            raise ValueError(f'{exc}. Your actual published artifact IDs: {own[-20:]}. '
                             'If none, publish_artifact first and use the returned ID; filenames and invented IDs are invalid.') from None
        unresolved = strings(unresolved or [], "unresolved")
        validate_confidence(confidence)
        if agent.role == "verifier":
            raise PolicyDenied("Verifier must submit verification_report")
        investigation = None
        if agent.id != self.root_id:
            self.exploration.check_completion(agent, artifact_ids, unresolved)
            if self.exploration.investigations.enabled:
                investigation = self.exploration.investigations.submission(agent, artifact_ids)
                if agent.status == 'completed':
                    prior = next(a for a in self.exploration.attempts() if a['agent_id'] == agent.id)
                    if prior['artifacts'] != artifact_ids:
                        raise PolicyDenied('This investigation is already accounted for; a completed attempt cannot be replaced')
                    return {'status': agent.status, 'artifacts': artifact_ids,
                            **self.exploration.investigations.metadata(investigation), 'already_accounted': True}
                self.exploration.investigations.check_candidates(agent, investigation, artifact_ids)
        if agent.id == self.root_id:
            self.candidate_checks.require(agent, artifact_ids)
            self.lead_recovery.require_deliverable(artifact_ids)
            self.lead_recovery.require_closed(agent)
            from .recovery_finalization import require as require_recovery_final
            require_recovery_final(self, agent, artifact_ids)
            self._completion_preflight(agent, artifact_ids, unresolved)
            if self.task.context.get("reviewed_program_summary"):
                candidate = self._artifact(artifact_ids[0]) if len(artifact_ids) == 1 else {}
                if (not self.program_delivery or candidate.get("type") != "program"
                        or candidate.get("author") != agent.id or not isinstance(candidate.get("content"), dict)
                        or candidate["content"].get("summary") != summary):
                    raise PolicyDenied("Use the exact reviewed summary from the selected program in "
                                       "host_workflow.delivery.candidates. To change it, publish and review a new program artifact.")
            if self.acceptance:
                accepted = self.acceptance(self.task, [self._artifact(id_) for id_ in artifact_ids])
                if inspect.isawaitable(accepted):
                    accepted = await accepted
                if accepted is not True:
                    raise PolicyDenied("Host acceptance check failed" + (": " + accepted if isinstance(accepted, str) else ""))
            self.final = {"summary": summary, "artifacts": artifact_ids, "unresolved": unresolved, "confidence": confidence}
        if agent.id != self.root_id and investigation is None and self.candidate_checks.contract and self.candidate_checks.contract.worker_submission_required:
            candidates = [ref for ref in artifact_ids if self._artifact(ref)['type'] == self.candidate_checks.contract.deliverable_type]
            self.candidate_checks.require(agent, candidates)
        if self.file_ownership:
            self.file_ownership.complete(agent, artifact_ids, summary)
        agent.status = "completed"
        agent.summary = summary
        self._save_agent(agent, "AGENT_COMPLETED")
        self.exploration.completed(agent, artifact_ids)
        return {"status": agent.status, "artifacts": artifact_ids,
                **(self.exploration.investigations.metadata(investigation) if investigation else {})}

    def _block(self, agent, reason):
        agent.status = "blocked"
        agent.summary = text(reason, "reason")
        self._save_agent(agent, "AGENT_BLOCKED")
        return {"status": "blocked"}

    async def _wait(self, agent, agent_ids=None):
        if agent.role == "verifier":
            raise PolicyDenied("Verifiers must inspect the assigned artifact and perform independent checks, then submit verification_report. Do not wait for the lead, which is waiting for your review")
        ancestors, parent = set(), agent.parent_id
        while parent:
            ancestors.add(parent)
            parent = self.agents[parent].parent_id
        ids = strings(agent_ids, "agent_ids") if agent_ids is not None else [id_ for id_ in self.agents if id_ != agent.id and id_ not in ancestors]
        if ancestors.intersection(ids):
            raise PolicyDenied("Do not wait for an ancestor agent; report findings or a blocker to it instead")
        if any(id_ not in self.agents or id_ == agent.id for id_ in ids):
            raise ValueError("wait needs known other agent IDs")
        if self.communication.config:
            visible = {r['id'] for r in self._visible_agents(agent)}
            if agent_ids is None:
                ids = [id_ for id_ in ids if id_ in visible]
            elif any(id_ not in visible for id_ in ids):
                raise PolicyDenied('Wait cannot inspect agents hidden by the communication policy')
        wake = await self.peer_waits.wait(agent, ids)
        names = self.agent_names()
        rows = [{"id": id_, "display_name": names[id_], "status": self.agents[id_].status, "summary": self.agents[id_].summary} for id_ in ids]
        reviews = []
        for id_ in ids:
            target = self.agents[id_].verification_target
            if target and self.peer_waits.visible(agent, self._artifact(target)):
                status = self._review_status(target)
                # The next context already supplies full checklists. Preserve
                # useful verdict/findings here without duplicating the contract.
                status['reports'] = [{k: r[k] for k in ('id', 'verdict', 'findings', 'evidence')} for r in status['reports']]
                reviews.append(status)
        return {"agents": [row for r in rows if (row := self.communication.roster_row(agent, r)) is not None],
                **wake, **({'verification_status': reviews} if reviews else {})}

    async def _cancel(self, agent, agent_id, reason):
        text(reason, "reason")
        if agent_id not in self.agents or agent_id == agent.id:
            raise PolicyDenied("Cannot cancel self or unknown agents")
        parent = self.agents[agent_id].parent_id
        while parent and parent != agent.id:
            parent = self.agents[parent].parent_id
        if parent != agent.id:
            raise PolicyDenied("Only descendants may be cancelled")
        targets = {agent_id}
        for _ in range(self.task.budget.max_agent_depth):
            targets.update(a.id for a in self.agents.values() if a.parent_id in targets)
        for id_ in targets:
            if not self.runners[id_].done():
                self.runners[id_].cancel()
        await asyncio.gather(*(self.runners[id_] for id_ in targets), return_exceptions=True)
        for id_ in targets:
            target = self.agents[id_]
            if target.status not in TERMINAL:
                target.status = "cancelled"
                target.summary = reason
                self._save_agent(target, "AGENT_CANCELLED")
        self.emit("BRANCH_CANCELLED", {"agents": sorted(targets), "reason": reason}, agent)
        return {"cancelled": sorted(targets)}

    async def _tool(self, agent, name, arguments):
        self.communication.validate_host()
        if name not in agent.tools:
            raise PolicyDenied("Tool not granted to this agent")
        if not isinstance(arguments, dict):
            raise ValueError("Tool arguments must be an object")
        tool = self.tools.get(name)
        if tool.permission == Permission.PROHIBITED:
            raise PolicyDenied("Tool is prohibited")
        if tool.permission == Permission.APPROVAL_REQUIRED:
            if tool.risk in {"high", "critical"}:
                proposals = [a for a in self.store.records(self.id, "artifact") if a["type"] == "action_proposal"
                             and a["author"] == agent.id and a["content"] == {"tool": name, "arguments": arguments}]
                if not any(self._verified(a["id"]) for a in proposals):
                    raise PolicyDenied("High-impact actions require independent review of an exact action_proposal artifact")
            self.emit("APPROVAL_REQUESTED", {"tool": name, "arguments": arguments}, agent)
            approved = self.approval(name, copy.deepcopy(arguments), agent.id) if self.approval else False
            if inspect.isawaitable(approved):
                approved = await approved
            if approved is not True:
                raise PolicyDenied("Host approval is required for this exact invocation")
            self.emit("APPROVAL_GRANTED", {"tool": name}, agent)
        if self.file_ownership:
            self.file_ownership.before_write(agent, name, arguments)
        reservation = self.ledger.reserve(agent.id, cost=tool.cost)
        try:
            self.ledger.count_tool()
        except BudgetExceeded:
            self._settle(reservation, 0, 0)
            raise
        self.emit("TOOL_CALLED", {"tool": name, "arguments": arguments, "review_after": tool.permission == Permission.REVIEW_AFTER}, agent, tool_cost=tool.cost)
        try:
            result = await self.tools.invoke(name, arguments)
            if len(canonical(result).encode()) > 64_000:
                raise ValueError("Tool output exceeds 64 KB; write an artifact and return a reference")
        except BaseException as exc:
            self.emit("TOOL_FAILED", {"tool": name, "error_type": type(exc).__name__}, agent)
            raise
        finally:
            self._settle(reservation, 0, tool.cost)
        self.emit("TOOL_COMPLETED", {"tool": name, "result": result}, agent)
        if (self.program_delivery and name == 'run_tests' and isinstance(result, dict)
                and result.get('success') is True
                and result.get('test_selection') == {'start_directory': '.', 'pattern': 'test*.py'}
                and (agent.id == self.root_id or agent.role == 'verifier')
                and agent.id in self.program_delivery.program.state(agent)[2]):
            await self.program_delivery.program.worker_regressions.evaluate(agent)
        return result
