"""Operator settlement for one lost provider response after a checked file operation."""
from dataclasses import asdict
import json
import re

from .budgets import Account, BudgetExceeded, Ledger
from .file_recovery import confirm_observation, digest
from .models import Budget, positive
from .store import canonical


def settle(store, directory, task_id, request_id, usage):
    if not isinstance(request_id,str) or not re.fullmatch(r'event_[0-9a-f]{12}', request_id):
        raise ValueError('A pending model request event ID is required.')
    if usage != {'mode':'reservation'}:
        if (not isinstance(usage, dict) or set(usage) != {'mode','tokens','cost','reference'}
                or usage['mode'] != 'reported' or type(usage['tokens']) is not int
                or not isinstance(usage['reference'], str) or not 1 <= len(usage['reference'].strip()) <= 200):
            raise ValueError('Provide reported tokens, cost and a short provider usage reference, or choose full reservation.')
        positive(usage['tokens'], 'tokens', zero=True)
        positive(usage['cost'], 'cost', zero=True)
    with store.db:
        store.db.execute('BEGIN IMMEDIATE')
        if not store.verify_integrity():
            raise ValueError('Audit integrity check failed.')
        events = store.events(task_id)
        pending = {}
        tools = {}
        for e in events:
            actor, kind, p = e['agent_id'], e['event_type'], e['payload']
            if kind == 'MODEL_REQUESTED':
                pending[actor] = e
            elif kind in ('MODEL_COMPLETED','MODEL_FAILED'):
                pending.pop(actor,None)
                if p.get('settled_request_id') == request_id:
                    if p['settlement'] != usage:
                        raise ValueError('This request already has a different settlement.')
                    return False
            elif kind == 'TOOL_CALLED':
                tools[actor] = e['event_id']
            elif kind in ('TOOL_FAILED','TOOL_COMPLETED'):
                tools.pop(actor,None)
            elif kind == 'CHECKPOINT_SAVED':
                tools.clear()
        if not events or events[-1]['event_type'] != 'FILE_EFFECT_OBSERVED' or len(pending) != 1:
            raise ValueError('Settlement needs an observed worker file effect and exactly one pending model request.')
        request, = pending.values()
        receipt = events[-1]['payload']
        if request['event_id'] != request_id or set(tools.values()) - {receipt['call_id']}:
            raise ValueError('The pending request or remaining tool effects do not match this recovery.')
        call = next(e for e in events if e['event_id'] == receipt['call_id'])
        intent = call['payload']['write_intent']
        if not intent.get('state_hash'):
            raise ValueError('This older run has no authenticated concurrent checkpoint.')
        row = store.db.execute('SELECT state FROM write_recovery WHERE task=?',(task_id,)).fetchone()
        if not row or digest(row[0].encode()) != intent['state_hash']:
            raise ValueError('Recovery checkpoint integrity check failed.')
        confirm_observation(directory,receipt)
        state = json.loads(row[0])
        ledger = Ledger(Budget(**state['task']['budget']))
        ledger.accounts = {k:Account(**v) for k,v in state['accounts'].items()}
        ledger.overrun, ledger.uncertain_calls = state['overrun'], state['uncertain_calls']
        actor, p = request['agent_id'], request['payload']
        reserved = (actor,p['reserved_tokens'],p['reserved_cost'])
        charged = reserved[1:] if usage['mode']=='reservation' else (usage['tokens'],usage['cost'])
        chain = {id(a) for a in ledger.chain(actor)}
        for a in ledger.accounts.values():
            tokens, cost = reserved[1:] if id(a) in chain else (0,0)
            if a.reserved_tokens != tokens or abs(a.reserved_cost-cost)>1e-9:
                raise ValueError('Ledger reservations differ from the audited pending request.')
        uncertain = usage['mode']=='reservation'
        try:
            ledger.settle(reserved,*charged,uncertain=uncertain)
        except BudgetExceeded:
            pass  # Preserve the actual reported overrun. Normal continuation refuses it.
        receipt = {**receipt, 'message': ('File inspection is complete. The peer call was settled. '
                   + ('Reported usage exceeded its reservation; check the run budget.' if ledger.overrun
                      else 'Continue the same run from this checkpoint.'))}
        state.update(accounts={k:asdict(v) for k,v in ledger.accounts.items()},overrun=ledger.overrun,
                     uncertain_calls=ledger.uncertain_calls,reconciled_write=receipt)
        for agent in state['agents']:
            if agent['id']==actor:
                agent['last_result'] = {'lost_response':True,'settled_request_id':request_id,'charged_tokens':charged[0],'charged_cost':charged[1]}
            if agent['id']==receipt['agent_id']:
                agent['last_result'] = {'reconciled_write':receipt}
                if receipt['outcome']=='expected_bytes_present':
                    state['recovered_edit_guard'] = {'actor':agent['id'],'turn':agent['turns_used']+1,
                        'tool':receipt['tool'],'args_hash':digest(canonical(call['payload']['arguments']).encode()),
                        'path':receipt['path'],'sha256':receipt['observed_sha256']}
        store._event(task_id,'MODEL_FAILED',{'error_type':'InterruptedProviderCall','message':'Response lost during process interruption',
            'usage_uncertain':uncertain,'settled_request_id':request_id,'settlement':usage},actor,
            token_cost=charged[0],tool_cost=charged[1])
        store.put(task_id,'checkpoint',state,'CHECKPOINT_SAVED')
        return True
