"""Compare peer discovery, group synthesis, lead-only and broadcast on a frozen receipt stream."""
import argparse
import json
from collections import defaultdict
from types import SimpleNamespace

from aawf.communication import allows_message
from aawf.store import canonical


SUBSCRIPTIONS = {'warehouse': ('returns','adjustments'), 'cashier':('refunds','adjustments'),
                 'fulfillment':('sales','orders'), 'carrier':('shipping','orders')}
RECEIPTS = [('a','sales',1,28), ('b','returns',1,-4), ('c','refunds',1,-3),
            ('d','shipping',1,7), ('a','sales',2,31), ('b','returns',1,-4)]
EXPECTED = {'a':(2,31),'b':(1,-4),'c':(1,-3),'d':(1,7)}
POLICIES = ('lead_only','broadcast','targeted','grouped')


def reconcile(records):
    by_id = defaultdict(lambda: defaultdict(set))
    for key,topic,revision,value in records:
        by_id[key][revision].add((topic,value))
    latest=[]
    for key,revisions in sorted(by_id.items()):
        revision=max(revisions)
        if len(revisions[revision])!=1:
            raise ValueError('Conflicting observations for one revision')
        topic,value=next(iter(revisions[revision]))
        latest.append((key,topic,revision,value))
    return latest


def evaluate(policy, limit, byte_limit=8192, receipts=RECEIPTS):
    if policy not in POLICIES or min(limit,byte_limit)<0:
        raise ValueError('Unknown policy or invalid limit')
    inbox=defaultdict(list)
    messages=[]
    used=0
    def send(sender,recipient,records):
        nonlocal used
        actor=lambda name: SimpleNamespace(id=name,role='lead' if name=='lead' else 'worker')
        if not allows_message('direct_peer','lead',actor(sender),actor(recipient)):
            raise ValueError('Invalid peer route')
        size=len(canonical([sender,recipient,records]).encode())
        if len(messages)>=limit or used+size>byte_limit:
            return
        used+=size
        messages.append((sender,recipient))
        inbox[recipient].extend(records)

    for record in receipts:
        subscribers = [peer for peer,(topic,_) in SUBSCRIPTIONS.items() if topic==record[1]]
        if not subscribers:
            raise ValueError('Unregistered topic')
        targets = ['lead'] if policy=='lead_only' else list(SUBSCRIPTIONS) if policy=='broadcast' else subscribers
        for target in targets:
            send('intake',target,[record])
    if policy!='lead_only':
        for peer,(topic,group) in SUBSCRIPTIONS.items():
            own=[r for r in inbox[peer] if r[1]==topic]
            if own:
                send(peer,group if policy=='grouped' else 'lead',reconcile(own))
        if policy=='grouped':
            for group in sorted({group for _,group in SUBSCRIPTIONS.values()}):
                if inbox[group]:
                    send(group,'lead',reconcile(inbox[group]))
    selected=reconcile(inbox['lead'])
    accepted={key:(rev,value) for key,_,rev,value in selected}==EXPECTED
    return dict(policy=policy,limit=limit,accepted=accepted,observed_total=sum(r[3] for r in selected),
                messages=len(messages),bytes=used,lead_deliveries=sum(b=='lead' for _,b in messages),
                irrelevant_reads=sum(r[1]!=topic for peer,(topic,_) in SUBSCRIPTIONS.items() for r in inbox[peer]),
                lead_inputs=selected, routes=messages)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--limit',type=int,nargs='+',default=[40,12,6])
    for limit in p.parse_args().limit:
        for policy in POLICIES:
            row=evaluate(policy,limit)
            print(json.dumps({k:v for k,v in row.items() if k not in ('lead_inputs','routes')}))
