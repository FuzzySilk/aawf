"""Agent turn execution and task lifecycle on the controller event loop."""
import asyncio
import copy
import time
from dataclasses import asdict

from .budgets import BudgetExceeded
from .models import Agent, TaskResult
from .providers import Decision, ProviderError, Usage
from .runtime_rules import TERMINAL, VerificationRequired
from .tools import PolicyDenied


def repeated_rejection(controller, agent, decision, result):
    """Count consecutive host rejections, ignoring changes to the prose of a draft."""
    review = agent.role == 'verifier' and decision.action == 'verification_report'
    if not review and (controller.exchange.mode != 'autonomous' or agent.role != 'worker' or agent.standby_from):
        return
    count = 1
    for entry in reversed(agent.history):
        prior = entry.get('result')
        if (entry.get('before_continuation') or entry.get('action') != decision.action
                or not isinstance(prior, dict) or prior.get('error_type') != result['error_type']
                or (not review and prior.get('error') != result['error'])):
            break
        count += 1
    if count < 2:
        return
    guidance = ('Change the rejected arguments or choose another permitted action. '
                f'A third consecutive rejection stops this {agent.role}.')
    if decision.action == 'publish_artifact':
        guidance += (' Use type, title and content. Only attach your own assigned source ID in '
                     'evidence_refs. Use evidence for artifact IDs only.')
    result['repeat_warning'] = guidance
    controller.emit('VERIFIER_REPEATED_REJECTION' if review else 'WORKER_REPEATED_REJECTION', {'action': decision.action, 'count': count,
                    'error_type': result['error_type'], 'limit': 3}, agent)
    if count >= 3:
        agent.status = 'blocked'
        agent.summary = f'{decision.action} rejected three consecutive times. Inspect the last action error.'
        controller._save_agent(agent, 'AGENT_STALLED')


async def prepare_model_call(controller, agent, recovery_feedback, recovery_messages):
    messages = list(recovery_messages)
    while True:
        if controller._halt.is_set() or controller.ledger.overrun:
            raise BudgetExceeded("Task halted at a budget boundary")
        context = controller._context(agent)
        if agent.fixed_worker_number is not None:
            context['agent']['fixed_worker_number'] = agent.fixed_worker_number
        messages.extend(context['messages'])
        context['messages'] = list(messages)
        controller._pending_messages[agent.id] = list(messages)
        if recovery_feedback:
            context['protocol_recovery'] = recovery_feedback
        estimate = controller.provider.estimate(context, controller.task.budget.max_output_tokens)
        if not isinstance(estimate, Usage):
            raise ProviderError("Provider estimate must return Usage")
        try:
            reservation = controller.ledger.reserve(agent.id, estimate.tokens, estimate.cost)
            return context, estimate, reservation
        except BudgetExceeded as exc:
            if not controller.ledger.blocked_by_reservations(agent.id, estimate.tokens, estimate.cost):
                controller.emit('MODEL_BUDGET_BLOCKED', {'reason': str(exc), **exc.diagnostics}, agent)
                raise
        # No await between failed admission and clearing: settlement cannot
        # be missed on the controller's single event loop. The task deadline
        # and cancellation still bound this wait. It spends no model turn.
        controller._budget_changed.clear()
        controller.emit('MODEL_BUDGET_WAIT', {'reason': 'Waiting for in-flight usage to settle',
                                      'requested_tokens': estimate.tokens,
                                      'requested_cost': estimate.cost}, agent)
        async with controller.scheduler.suspended(agent):
            await controller._budget_changed.wait()
            controller.emit('MODEL_BUDGET_READY', {}, agent)
        # Rebuild context and estimate before trying again: workers/reviewers
        # may have finished or sent messages while this agent was waiting.

async def run_agent(controller, agent: Agent) -> None:
    """Drive one existing role-bearing agent through admitted model/action turns."""
    agent.status = "running"
    controller._save_agent(agent, "AGENT_RUNNING")
    recovery_attempt = 0
    recovery_feedback = None
    recovery_messages = controller._pending_messages.get(agent.id, [])
    try:
        for step in range(agent.turns_used, controller.task.budget.max_steps_per_agent):
            await controller.exchange.before_turn(agent)
            if agent.status in TERMINAL:
                return
            async with controller.scheduler.turn(agent):
                if controller._halt.is_set() or controller.ledger.overrun:
                    raise BudgetExceeded("Task halted at a budget boundary")
                agent.steps = step
                output_limit = controller.task.budget.max_output_tokens
                context, estimate, reservation = await controller._prepare_model_call(agent, recovery_feedback, recovery_messages)
                agent.turns_used += 1
                recovery = {}
                if controller.recovery_workspace is not None and agent.id == controller.root_id and all(
                        a.id == agent.id or a.status == 'completed' for a in controller.agents.values()):
                    from .settlement import save_model_checkpoint
                    recovery['model_state_hash'] = save_model_checkpoint(controller)
                controller.emit("MODEL_REQUESTED", {**recovery, "reserved_tokens": estimate.tokens, "reserved_cost": estimate.cost,
                                               "recovery_attempt": recovery_attempt,
                                               "context_profile": context.get('context_profile', {})}, agent)
                try:
                    decision = await controller.provider.next(copy.deepcopy(context), output_limit)
                except BaseException as exc:
                    usage = exc.usage if isinstance(exc, ProviderError) else None
                    controller.emit("MODEL_FAILED", {"error_type": type(exc).__name__, "usage_uncertain": usage is None,
                                               "message": exc.safe_message if isinstance(exc, ProviderError) else "Provider request interrupted or failed",
                                               "diagnostics": exc.diagnostics if isinstance(exc, ProviderError) else {},
                                               "recovery_attempt": recovery_attempt}, agent,
                              token_cost=usage.tokens if usage else estimate.tokens, tool_cost=usage.cost if usage else estimate.cost)
                    controller._settle(reservation, usage.tokens if usage else estimate.tokens,
                                       usage.cost if usage else estimate.cost, uncertain=usage is None)
                    if (isinstance(exc, ProviderError) and exc.retryable and usage is not None
                            and recovery_attempt < controller.task.budget.max_action_retries
                            and step + 1 < controller.task.budget.max_steps_per_agent):
                        recovery_attempt += 1
                        recovery_messages = context["messages"]
                        recovery_feedback = {
                            "instruction": "The previous response was rejected before any action executed. Return one concise valid action envelope. Do not repeat already completed actions in recent_history.",
                            "attempt": recovery_attempt, "diagnostics": exc.diagnostics,
                        }
                        controller.emit("MODEL_RECOVERY_SCHEDULED", {"attempt": recovery_attempt}, agent)
                        continue  # Next iteration must reserve again; no dispatch on failure.
                    raise
                if not isinstance(decision, Decision) or not isinstance(decision.usage, Usage):
                    controller._settle(reservation, estimate.tokens, estimate.cost, uncertain=True)
                    raise ProviderError("Provider must return Decision with validated Usage")
                controller.emit("MODEL_COMPLETED", {"action": decision.action, "cost": decision.usage.cost,
                                              "usage": asdict(decision.usage), "diagnostics": decision.diagnostics,
                                              "recovery_attempt": recovery_attempt}, agent,
                          token_cost=decision.usage.tokens)
                controller._settle(reservation, decision.usage.tokens, decision.usage.cost)
                recovery_attempt = 0
                recovery_feedback = None
                recovery_messages = []
                try:
                    if decision.action == 'report_blocker':
                        controller.exchange.check_blocker(agent, context)
                    result = await controller.dispatch(agent, decision.action, copy.deepcopy(decision.arguments))
                except (ValueError, TypeError, KeyError, PolicyDenied) as exc:
                    result = {"error": str(exc), "error_type": type(exc).__name__}
                    from .diagnostics import CompletionDenied
                    if isinstance(exc, CompletionDenied):
                        result['error_type'] = 'PolicyDenied'  # Preserve existing action-error consumers.
                    if isinstance(exc, VerificationRequired):
                        result["verification_required"] = exc.targets
                    if isinstance(exc, PolicyDenied):
                        from .diagnostics import diagnose_block
                        result['diagnosis'] = diagnose_block(controller, agent, decision.action, decision.arguments, exc)
                    repeated_rejection(controller, agent, decision, result)
                    controller.emit("POLICY_BLOCKED" if isinstance(exc, PolicyDenied) else "ACTION_REJECTED", result, agent)
                if agent.standby_from:
                    controller.exchange.finish_reply(agent, 'error' not in result)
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
                controller._pending_messages[agent.id] = []
                if controller.action_observer and agent.status not in TERMINAL:
                    reason = controller.action_observer(agent, decision.action, decision.arguments, result)
                    if reason:
                        agent.status, agent.summary = 'blocked', reason
                        controller._save_agent(agent, 'AGENT_STALLED')
                        if agent.id == controller.root_id:
                            controller._pause_requested = True
                        elif agent.role != 'verifier' and controller.agents[agent.parent_id].status not in TERMINAL:
                            controller._notify_parent(agent, reason, type='BLOCKER', priority='high')
                if agent.status in TERMINAL:
                    return
                await asyncio.sleep(0)  # Fairness for providers that return synchronously.
        raise BudgetExceeded("Agent step limit reached; no unbounded polling/retries")
    except asyncio.CancelledError:
        agent.status = "paused" if controller._pause_requested else "cancelled"
        agent.summary = "Paused by task controller" if controller._pause_requested else "Cancelled by task controller"
        controller._save_agent(agent, "AGENT_PAUSED" if controller._pause_requested else "AGENT_CANCELLED")
        raise
    except BudgetExceeded as exc:
        agent.status = "budget_exhausted"
        agent.summary = str(exc)
        controller._save_agent(agent, "BUDGET_EXHAUSTED")
    except Exception as exc:
        if agent.standby_from and isinstance(exc, ProviderError):
            controller.exchange.finish_reply(agent, False)
            return
        agent.status = "failed"
        agent.summary = exc.safe_message if isinstance(exc, ProviderError) else f"Agent failed: {type(exc).__name__}"
        controller._save_agent(agent, "AGENT_FAILED")

async def run_task(controller):
    if controller._used:
        raise RuntimeError("Controllers are single-use")
    controller.communication.validate_host()
    controller._used = True
    controller.started = time.monotonic() - controller._elapsed_before
    if controller._resuming:
        controller.emit('TASK_RESUMED', {'task': asdict(controller.task), 'elapsed_before': controller._elapsed_before})
    else:
        controller.emit("TASK_STARTED", asdict(controller.task))
    from .run_manifest import session_configuration
    controller.emit('SESSION_CONFIGURED', session_configuration(controller))
    if controller._resuming:
        root = controller.agents[controller.root_id]
        # Publish the whole restored roster before any model request. Restore
        # itself is read-only because the dashboard also uses it for preflight.
        for agent in controller.agents.values():
            if agent.status == 'pending':
                controller._save_agent(agent, 'AGENT_RESUMED')
        async def finished():
            return
        for agent in controller.agents.values():
            controller.runners[agent.id] = asyncio.create_task(controller._run_agent(agent) if agent.status == 'pending' else finished())
    else:
        root = controller._new_agent(controller.task.objective, role="lead")
        controller.root_id = root.id
    try:
        if not controller._resuming and controller.task.features.mode == "fixed":
            assignments = controller.task.context.get('fixed_file_assignments')
            objectives = ([controller.task.objective] * controller.exploration.config.workers
                          if controller.exploration.config else controller.task.fixed_subtasks)
            for index, objective in enumerate(objectives):
                snapshot = {"task": controller.task.objective}
                if controller.exploration.config:
                    snapshot['exploration'] = controller.exploration.assignment(index)
                worker = controller._new_agent(objective, root, snapshot=snapshot, fixed_worker_number=index + 1,
                                         files=assignments[index] if assignments is not None else None)
                if controller.exploration.config:
                    controller.emit('EXPLORATION_ASSIGNED', {'agent_id': worker.id, **snapshot['exploration']}, worker)
        await asyncio.wait_for(asyncio.shield(controller.runners[root.id]), timeout=max(0, controller.task.budget.max_wall_time - controller._elapsed_before))
        if root.status == 'budget_exhausted':
            controller._pause_requested = True
    except asyncio.TimeoutError:
        controller._pause_requested = True
        controller.emit("BUDGET_EXHAUSTED", {"reason": "wall time"})
    except asyncio.CancelledError:
        if not controller._stop_requested and not controller._pause_requested:
            raise
    except (ValueError, PolicyDenied, BudgetExceeded) as exc:
        controller.emit("TASK_SETUP_FAILED", {"reason": str(exc)})
    finally:
        controller._halt.set()
        for runner in controller.runners.values():
            if not runner.done():
                runner.cancel()
        await asyncio.gather(*controller.runners.values(), return_exceptions=True)
        for agent in controller.agents.values():
            if agent.status not in TERMINAL:
                agent.status = "paused" if controller._pause_requested else "cancelled"
                agent.summary = "Paused before execution" if controller._pause_requested else "Cancelled before execution"
                controller._save_agent(agent, "AGENT_PAUSED" if controller._pause_requested else "AGENT_CANCELLED")
    return save_result(controller, root)


def save_result(controller, root):
    """Record outcomes identically for live runs and host-only finalization."""
    artifacts = controller.store.records(controller.id, "artifact")
    reports = controller.store.records(controller.id, "verification")
    final = controller.final or {}
    events = controller.store.events(controller.id)
    costs = controller.ledger.totals(root.id)
    costs["model_cost"] = round(sum(e["payload"].get("cost", 0) if e["event_type"] == "MODEL_COMPLETED" else e["tool_cost"]
                                    for e in events if e["event_type"] in {"MODEL_COMPLETED", "MODEL_FAILED"}), 8)
    costs["tool_cost"] = round(sum(e["tool_cost"] for e in events if e["event_type"] == "TOOL_CALLED"), 8)
    status = "completed" if controller.final else ("paused" if controller._pause_requested else "cancelled" if controller._stop_requested else "blocked" if root.status == "blocked" else "failed" if root.status == "failed" else "partial")
    verified = bool(final) and bool(final.get("artifacts")) and all(controller._verified(id_) for id_ in final["artifacts"])
    result = TaskResult(controller.id, status,
                        {"summary": final.get("summary", "Stopped by user" if controller._stop_requested else root.summary or "Task stopped before acceptance"),
                         "artifacts": [a for a in artifacts if a["id"] in final.get("artifacts", [])] if final else artifacts},
                        verified, final.get("confidence"), final.get("artifacts", []),
                        final.get("unresolved", []) if final else [a.summary for a in controller.agents.values() if a.status != "completed" and a.summary],
                        len(controller.agents), costs, time.monotonic() - controller.started, reports)
    controller.store.put(controller.id, "result", {"id": controller.id, **result.to_dict()}, "TASK_COMPLETED")
    from .continuation import save_checkpoint
    save_checkpoint(controller, result)
    return result
