"""Operator settlement for lost provider responses after a checked file operation."""
from dataclasses import asdict
import json
import re
import time

from .budgets import Account, BudgetExceeded, Ledger
from .file_recovery import confirm_observation, digest
from .models import Budget, positive
from .store import canonical


def save_model_checkpoint(controller):
    from .continuation import checkpoint_state
    state = checkpoint_state(controller, time.monotonic() - controller.started, 'paused')
    body = canonical(state)
    with controller.store.db as db:
        db.execute('CREATE TABLE IF NOT EXISTS model_recovery (task TEXT PRIMARY KEY, state TEXT NOT NULL)')
        db.execute('INSERT OR REPLACE INTO model_recovery VALUES(?,?)', (controller.id,body))
    return digest(body.encode())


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
        tail = events[-1] if events else {}
        receipt = tail.get('payload', {})
        model_only = tail.get('event_type') == 'MODEL_REQUESTED' and bool(receipt.get('model_state_hash'))
        if not model_only and tail.get('event_type') not in ('FILE_EFFECT_OBSERVED','PEER_SETTLEMENT_PENDING'):
            raise ValueError('No authenticated recovery point for this settlement.')
        request = next((e for e in pending.values() if e['event_id'] == request_id), None)
        if request is None or set(tools.values()) - {receipt.get('call_id')}:
            raise ValueError('The pending request or remaining tool effects do not match this recovery.')
        if model_only:
            if len(pending) != 1 or request is not tail:
                raise ValueError('Expected a single pending lead call.')
            row = store.db.execute('SELECT state FROM model_recovery WHERE task=?', (task_id,)).fetchone()
            expected_hash = receipt['model_state_hash']
        else:
            call = next(e for e in events if e['event_id'] == receipt['call_id'])
            intent = call['payload']['write_intent']
            row = store.db.execute('SELECT state FROM write_recovery WHERE task=?',(task_id,)).fetchone()
            expected_hash = receipt.get('state_hash') or intent.get('state_hash')
        if not row or digest(row[0].encode()) != expected_hash:
            raise ValueError('Recovery checkpoint integrity check failed.')
        state = json.loads(row[0])
        if model_only:
            if state['root_id'] != request['agent_id'] or state['id'] != task_id:
                raise ValueError('Model recovery checkpoint belongs to another request.')
        elif receipt.get('workspace') == 'private':
            from .private_recovery import confirm
            confirm(store, task_id, receipt, state['task']['context']['private_source_files'])
        else:
            confirm_observation(directory,receipt)
        ledger = Ledger(Budget(**state['task']['budget']))
        ledger.accounts = {k:Account(**v) for k,v in state['accounts'].items()}
        ledger.overrun, ledger.uncertain_calls = state['overrun'], state['uncertain_calls']
        actor, p = request['agent_id'], request['payload']
        reserved = (actor,p['reserved_tokens'],p['reserved_cost'])
        charged = reserved[1:] if usage['mode']=='reservation' else (usage['tokens'],usage['cost'])
        totals = {id(account): [0, 0.0] for account in ledger.accounts.values()}
        for peer, event in pending.items():
            for account in ledger.chain(peer):
                total = totals[id(account)]
                total[0] += event['payload']['reserved_tokens']
                total[1] += event['payload']['reserved_cost']
        for account in ledger.accounts.values():
            tokens, cost = totals[id(account)]
            if account.reserved_tokens != tokens or abs(account.reserved_cost-cost)>1e-9:
                raise ValueError('Ledger reservations differ from the audited pending requests.')
        uncertain = usage['mode']=='reservation'
        try:
            ledger.settle(reserved,*charged,uncertain=uncertain)
        except BudgetExceeded:
            pass  # Preserve the actual reported overrun. Normal continuation refuses it.
        receipt = {k:v for k,v in receipt.items() if k != 'state_hash'}
        receipt = {**receipt, 'message': ('File inspection is complete. The peer call was settled. '
                   + ('Reported usage exceeded its reservation; check the run budget.' if ledger.overrun
                      else 'Continue the same run from this checkpoint.'))}
        state.update(accounts={k:asdict(v) for k,v in ledger.accounts.items()},overrun=ledger.overrun,
                     uncertain_calls=ledger.uncertain_calls)
        if not model_only:
            state['reconciled_write'] = receipt
        for agent in state['agents']:
            if agent['id']==actor:
                agent['last_result'] = {'lost_response':True,'settled_request_id':request_id,'charged_tokens':charged[0],'charged_cost':charged[1]}
            if not model_only and agent['id']==receipt['agent_id']:
                agent['last_result'] = {'reconciled_write':receipt}
                if receipt['outcome']=='expected_bytes_present':
                    state['recovered_edit_guard'] = {'actor':agent['id'],
                        'tool':receipt['tool'],'args_hash':digest(canonical(call['payload']['arguments']).encode()),
                        'path':receipt['path'],'sha256':receipt['observed_sha256']}
        store._event(task_id,'MODEL_FAILED',{'error_type':'InterruptedProviderCall','message':'Response lost during process interruption',
            'usage_uncertain':uncertain,'settled_request_id':request_id,'settlement':usage},actor,
            token_cost=charged[0],tool_cost=charged[1])
        if len(pending) == 1:
            store.put(task_id,'checkpoint',state,'CHECKPOINT_SAVED')
        else:
            body = canonical(state)
            store.db.execute('UPDATE write_recovery SET state=? WHERE task=?',(body,task_id))
            store._event(task_id,'PEER_SETTLEMENT_PENDING',{
                **receipt, 'state_hash':digest(body.encode()),
                'message':f'{len(pending)-1} provider request(s) still need settlement before continuing.'})

        return True
