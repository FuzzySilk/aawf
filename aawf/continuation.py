"""Restore settled checkpoints, including host-reconciled file writes."""
import copy
from dataclasses import asdict

from .budgets import Account, Ledger, BudgetExceeded
from .models import Agent, Budget, Features, Task

SAFE_TOOLS = {'read_file', 'write_file', 'edit_file', 'list_files', 'run_awk', 'run_sql', 'run_python', 'run_tests', 'run_check',
              'web_fetch', 'web_read', 'web_sources', 'web_find', 'web_search'}


def task_from_dict(value):
    value = copy.deepcopy(value)
    value.setdefault('validation_version', 0)  # Do not silently reinterpret historical reviews.
    value['budget'] = Budget(**value['budget'])
    value['features'] = Features(**value['features'])
    if value.get('organization') is not None:
        from .organization import Organization
        value['organization'] = Organization.from_dict(value['organization'])
    return Task(**value)


def checkpoint_state(controller, elapsed, status):
    return {'id': controller.id, 'version': 1, 'task': asdict(controller.task),
             'root_id': controller.root_id, 'agents': [asdict(a) for a in controller.agents.values()],
             'mailboxes': controller.mailboxes, 'pending_messages': controller._pending_messages,
             'accounts': {k: asdict(v) for k, v in controller.ledger.accounts.items()},
             'tool_calls': controller.ledger.tool_calls, 'uncertain_calls': controller.ledger.uncertain_calls,
             'overrun': controller.ledger.overrun, 'elapsed': elapsed, 'status': status,
             'recovered_edit_guard': controller.recovered_edit_guard}


def save_checkpoint(controller, result):
    state = checkpoint_state(controller, result.elapsed_time, result.status)
    controller.store.put(controller.id, 'checkpoint', state, 'CHECKPOINT_SAVED')


def load_checkpoint(store, task_id):
    if not store.verify_integrity():
        raise ValueError('Audit integrity check failed; continuation is disabled')
    events = store.events(task_id)
    if not events:
        raise ValueError('No saved task')
    if events[-1]['event_type'] == 'CHECKPOINT_SAVED':
        state = events[-1]['payload']['record']
        if state.get('version') != 1:
            raise ValueError('Unsupported checkpoint version')
    elif events[-1]['event_type'] == 'PEER_SETTLEMENT_PENDING':
        raise ValueError('Settle the remaining provider requests before continuing this run.')
    elif events[-1]['event_type'] == 'TASK_COMPLETED':
        state = _import_legacy(store, task_id, events)
    else:
        raise ValueError('This run did not stop cleanly. Automatic continuation is disabled because an action outcome may be unknown')
    if state['status'] == 'completed':
        raise ValueError('This task is already completed')
    if state['overrun']:
        raise ValueError('Provider usage exceeded its reservation; reconcile that accounting failure before continuing')
    if any(a['reserved_tokens'] or abs(a['reserved_cost']) > 1e-9 for a in state['accounts'].values()):
        raise ValueError('Unsettled reservations prevent continuation')
    pending = {}
    for e in events:
        if e['event_type'] == 'TOOL_CALLED':
            pending[e['agent_id']] = (e['event_id'], e['payload']['tool'])
        elif e['event_type'] == 'CHECKPOINT_SAVED':
            receipt = e['payload']['record'].get('reconciled_write', {})
            actor = receipt.get('agent_id')
            if actor and pending.get(actor) == (receipt.get('call_id'), receipt.get('tool', 'write_file')):
                del pending[actor]
        elif e['event_type'] == 'TOOL_COMPLETED':
            pending.pop(e['agent_id'], None)
        elif e['event_type'] == 'TOOL_FAILED':
            _, name = pending.pop(e['agent_id'], (None, None))
            if name not in SAFE_TOOLS:
                raise ValueError('An external tool failed with a potentially unknown outcome; automatic continuation is disabled')
    if pending:
        raise ValueError('An unfinished tool invocation prevents automatic continuation')
    return copy.deepcopy(state)


def restore_controller(controller, state, budget, *, python_sandbox=None, note='', finalization_only=False):
    """Host-supplied total limits; all previous charges, IDs and verdicts survive."""
    old = Budget(**state['task']['budget'])
    from .recovery_finalization import validate as validate_finalization
    if state['task']['context'].get('review_packets', False) != controller.task.context.get('review_packets', False):
        raise ValueError('Cannot change packet review permission on continuation')
    if state['task']['context'].get('relay_evidence', False) != controller.task.context.get('relay_evidence', False):
        raise ValueError('Cannot change evidence relay policy on continuation')
    if state['task']['context'].get('swarm_completion', 'strict') != controller.task.context.get('swarm_completion', 'strict'):
        raise ValueError('Cannot change swarm completion policy on continuation')
    if state['task']['context'].get('swarm_exchange', 'standard') != controller.task.context.get('swarm_exchange', 'standard'):
        raise ValueError('Cannot change swarm exchange on continuation')
    if validate_finalization(state['task']['context'].get('recovery_finalization')) != validate_finalization(controller.task.context.get('recovery_finalization')):
        raise ValueError('Continuation requires the same recovery finalization policy')
    if state['task']['context'].get('candidate_contract') != controller.task.context.get('candidate_contract'):
        raise ValueError('Continuation requires the same candidate-check contract and implementation; old runs cannot acquire a new contract')
    if bool(state['task']['context'].get('artifact_only')) != bool(controller.task.context.get('artifact_only')):
        raise ValueError('Continuation cannot change artifacts-only execution')
    from .store import canonical
    if tuple(state['task'].get('evidence_packets', ())) != controller.task.evidence_packets:
        raise ValueError('Continuation requires the original evidence packets in the same order')
    if canonical(state['task'].get('worker_briefs', [])) != canonical([asdict(b) for b in controller.task.worker_briefs]):
        raise ValueError('Continuation requires the same worker briefs, recipients and verifier access')
    if canonical(state['task'].get('organization')) != canonical(asdict(controller.task.organization) if controller.task.organization else None):
        raise ValueError('Continuation requires the same saved organization; start a new run to change it')
    saved_env = state['task']['context'].get('execution_environment')
    if state['task']['context'].get('web_research') != controller.task.context.get('web_research'):
        raise ValueError('Continuation requires the same web research hosts, seed URLs and request limit')
    if state['task']['context'].get('web_search_cost') != controller.task.context.get('web_search_cost'):
        raise ValueError('Continuation requires the same configured Brave per-search cost')
    if state['task']['context'].get('research_contract') != controller.task.context.get('research_contract'):
        raise ValueError('Continuation requires the same research question contract')
    from .acceptance_profiles import validate as validate_acceptance
    saved_acceptance = validate_acceptance(state['task']['context'].get('host_acceptance'))
    if saved_acceptance != validate_acceptance(controller.task.context.get('host_acceptance')):
        raise ValueError('Continuation requires the same host acceptance profile and check hash')
    selected_env = controller.task.context.get('execution_environment')
    if saved_env is not None:
        from .dependencies import validate_environment
        validate_environment(saved_env)
        if selected_env != saved_env:
            raise ValueError('Continuation requires the same immutable Python environment')
    if python_sandbox and not {'run_python', 'run_tests'}.issubset(controller.tools.names()):
        raise ValueError('The Python execution tools are unavailable')
    cumulative = {'max_agents', 'max_agent_depth', 'max_tokens', 'max_tool_calls',
                  'max_wall_time', 'max_external_cost', 'max_steps_per_agent'}
    if any(getattr(budget, k) < getattr(old, k) for k in cumulative):
        raise ValueError('Continuation limits are cumulative totals and cannot be reduced')
    if budget.max_wall_time <= state['elapsed']:
        raise ValueError('Increase the total time allowance before continuing')
    task = copy.deepcopy(state['task'])
    if saved_env is None and selected_env is not None:
        # Historical test evidence lacks an environment and must be rerun.
        task['context']['execution_environment'] = selected_env
        task['context']['python_profile'] = selected_env['profile']
    task['budget'] = asdict(budget)
    if python_sandbox is not None:
        if task['context'].get('python_sandbox') and not python_sandbox:
            raise ValueError('Cannot remove the Python verification requirement during continuation')
        task['context']['python_sandbox'] = python_sandbox
    controller.task = task_from_dict(task)
    controller.id = state['id']
    controller.root_id = state['root_id']
    controller.ledger = Ledger(budget, task['context'].get('completion_reserve_percent', 0))
    token_delta = budget.max_tokens - old.max_tokens
    cost_delta = budget.max_external_cost - old.max_external_cost
    for id_, data in state['accounts'].items():
        account = Account(**data)
        account.token_limit += token_delta
        account.cost_limit += cost_delta
        controller.ledger.accounts[id_] = account
    controller.ledger.tool_calls = state['tool_calls']
    controller.ledger.uncertain_calls = state['uncertain_calls']
    controller.ledger.overrun = state['overrun']
    controller.mailboxes = copy.deepcopy(state['mailboxes'])
    controller._pending_messages = copy.deepcopy(state.get('pending_messages', {}))
    controller.recovered_edit_guard = state.get('recovered_edit_guard')
    retired = set()
    for event in controller.store.events(controller.id):
        if event['event_type'] == 'BRANCH_CANCELLED':
            retired.update(event['payload']['agents'])
        elif event['event_type'] == 'BLOCKED_ASSIGNMENT_REPLACED':
            retired.add(event['payload']['blocked_worker'])
    for data in state['agents']:
        agent = Agent(**copy.deepcopy(data))
        controller.agents[agent.id] = agent
    accounted = controller.exchange.exceptions()
    for agent in controller.agents.values():
        if not set(agent.tools).issubset(controller.tools.names()):
            raise ValueError('A saved tool capability is unavailable in the current host')
        # A blocked scoped investigation belongs to the lead's recovery decision.
        scoped_block = agent.status == 'blocked' and agent.snapshot.get('research_question_id')
        if (not finalization_only and agent.status != 'completed' and agent.id not in retired
                and agent.id not in accounted and not scoped_block):
            previous_stop = agent.summary
            agent.status = 'pending'
            agent.summary = 'Resumed from saved checkpoint'
            controller._resumed_agents.add(agent.id)
            for entry in agent.history:
                entry['before_continuation'] = True
            if python_sandbox:
                # The only new tools selectable by the GUI are this fixed sandbox
                # capabilities. Existing restrictions otherwise remain intact.
                additions = [n for n in ('run_python', 'run_tests', 'run_check') if n in controller.tools.names()]
                agent.tools = tuple(dict.fromkeys([*agent.tools, *additions]))
            agent.last_result = {'continuation': True, 'previous_result': agent.last_result,
                                 'previous_stop_reason': previous_stop,
                                 'host_note': note,
                                 'instruction': 'Continue from saved files and artifacts. Previous results, stop reasons and messages are historical, not current agent status. Consult agents, verification_status and budget for current state. Prior actions already executed; do not replay them. Use the currently listed tools. Inspect current source before revising.'}
    for id_, name in controller.agent_names().items():
        controller.agents[id_].display_name = name
    controller.admission.check_roster(controller.agents.values())
    controller.communication.restore_check()
    controller.exploration.restore_check()
    controller.work_ledger.restore_check()
    controller.lead_recovery.restore_check()
    controller.recovery_actions.restore_check()
    root = controller.agents[controller.root_id]
    if finalization_only:
        # The trusted host can recheck a saved completion request without admitting any turns.
        controller._used = True
        controller._elapsed_before = state['elapsed']
        return controller
    if root.turns_used >= budget.max_steps_per_agent:
        raise ValueError('Increase the total turns per agent before continuing')
    remaining_tokens, remaining_cost = controller.ledger.remaining(root.id)
    if remaining_tokens <= 0 or (remaining_cost <= 0 and budget.max_external_cost > 0):
        raise ValueError('Increase the exhausted total token or cost limit before continuing')
    controller._elapsed_before = state['elapsed']
    controller._resume_limit_changes = {name:{'previous':value,'current':getattr(budget,name)}
        for name,value in asdict(old).items() if value != getattr(budget,name)}
    controller._resuming = True
    return controller


def _import_legacy(store, task_id, events):
    """Upgrade a clean pre-checkpoint GUI run with reconstructible child limits."""
    task = next(e['payload'] for e in events if e['event_type'] == 'TASK_STARTED')
    agents = store.records(task_id, 'agent')
    if any(a['role'] not in {'lead', 'verifier'} for a in agents):
        raise ValueError('This older run has worker budget limits that were not checkpointed; its files remain available, but exact continuation is unavailable')
    ledger = Ledger(Budget(**task['budget']))
    reservations, histories, pending_actions, turns, mailboxes = {}, {}, {}, {}, {}
    def finish(id_, result):
        action = pending_actions.pop(id_, None)
        if action:
            histories[id_].append({'action': action, 'result': result})
    for e in events:
        id_, p, kind = e['agent_id'], e['payload'], e['event_type']
        if kind in {'AGENT_STARTED', 'AGENT_SPAWNED'}:
            a = p['record']
            ledger.add(a['id'], a['parent_id'])
            histories[a['id']], mailboxes[a['id']], turns[a['id']] = [], [], 0
        elif kind == 'MODEL_REQUESTED':
            reservations[id_] = ledger.reserve(id_, p['reserved_tokens'], p['reserved_cost'])
            turns[id_] += 1
        elif kind in {'MODEL_COMPLETED', 'MODEL_FAILED'}:
            cost = p['cost'] if kind == 'MODEL_COMPLETED' else e['tool_cost']
            try:
                ledger.settle(reservations.pop(id_), e['token_cost'], cost, uncertain=p.get('usage_uncertain', False))
            except BudgetExceeded:
                pass  # Keep the accounted overrun; load_checkpoint rejects it.
        elif kind == 'TOOL_CALLED':
            ledger.count_tool()
            charge = ledger.reserve(id_, cost=e['tool_cost'])
            ledger.settle(charge, 0, e['tool_cost'])
        elif kind == 'ACTION_REQUESTED':
            finish(id_, {'note': 'Legacy action result was not persisted; inspect saved state rather than replaying the action'})
            pending_actions[id_] = p['action']
        elif kind == 'TOOL_COMPLETED':
            finish(id_, p['result'])
        elif kind in {'POLICY_BLOCKED', 'ACTION_REJECTED'}:
            finish(id_, p)
        elif kind == 'ARTIFACT_CREATED':
            finish(id_, p['record'])
        elif kind == 'VERIFICATION_STARTED':
            finish(id_, {'agent_id': p['verifier_id']})
        elif kind == 'MESSAGE_SENT':
            message = p['record']
            mailboxes[message['to']].append(message)
        elif kind == 'MESSAGES_DELIVERED':
            mailboxes[id_] = [m for m in mailboxes[id_] if m['id'] not in p['ids']]
    for id_ in list(pending_actions):
        finish(id_, {'note': 'Inspect saved state before continuing this legacy run'})
    if reservations:
        raise ValueError('Legacy run has unsettled API usage')
    result = store.records(task_id, 'result')[-1]
    root_id = next(a['id'] for a in agents if a['parent_id'] is None)
    totals = ledger.totals(root_id)
    if totals['total_tokens'] != result['cost']['total_tokens'] or abs(totals['external_cost'] - result['cost']['external_cost']) > 1e-8:
        raise ValueError('Legacy usage could not be reconciled with its saved result')
    for a in agents:
        a['turns_used'] = turns[a['id']]
        a['history'] = histories[a['id']][-8:]
        a['last_result'] = a['history'][-1]['result'] if a['history'] else None
    return {'id': task_id, 'version': 1, 'task': task, 'root_id': root_id,
            'agents': agents, 'mailboxes': mailboxes, 'pending_messages': {},
            'accounts': {k: asdict(v) for k, v in ledger.accounts.items()},
            'tool_calls': ledger.tool_calls, 'uncertain_calls': ledger.uncertain_calls,
            'overrun': ledger.overrun, 'elapsed': result['elapsed_time'], 'status': result['status']}
