"""Bounded small-team decision experiments on a public packing problem."""
import argparse
import asyncio
import itertools
import json
import re
import time
from collections import Counter
from math import sqrt
from pathlib import Path
from types import SimpleNamespace

from aawf.communication import allows_message
from examples.research_decisions import Session, context


ITEMS = [(4, 7), (7, 13), (5, 11), (3, 5), (8, 16), (6, 10), (2, 3)]
POLICIES = ('isolated', 'coordinator_mediated', 'direct_peer')


def optimum(capacity):
    return max(sum(value for _, value in selected)
               for size in range(len(ITEMS) + 1) for selected in itertools.combinations(ITEMS, size)
               if sum(weight for weight, _ in selected) <= capacity)


def route(policy, sender, recipient, value, messages):
    actor = lambda name: SimpleNamespace(id=name, role='lead' if name == 'lead' else 'worker')
    if not allows_message(policy, 'lead', actor(sender), actor(recipient)):
        raise ValueError('Route is outside the communication policy')
    messages.append(dict(sender=sender, recipient=recipient, value=value))


def recruit(values, limit):
    if len(values) >= limit:
        return False
    valid = [v for v in values if type(v) is int]
    return len(values) < 2 or not valid or Counter(valid).most_common(1)[0][1] <= len(values) / 2


def integer_answer(value):
    if type(value) is int:
        return value
    if isinstance(value, str) and re.fullmatch(r'-?[0-9]{1,12}', value.strip()):
        return int(value)
    return None


def measures(proposals, revision, final, expected):
    valid = [v for v in proposals if type(v) is int]
    counts = Counter(valid)
    plurality = max(counts.values(), default=0)
    after = [*proposals[:-1], revision] if revision is not None else proposals
    return dict(accepted=final == expected, distinct_initial_answers=len(counts),
                repeated_initial_answers=len(valid)-len(counts), missing_initial_answers=len(proposals)-len(valid),
                unanimous_wrong=len(proposals)>1 and len(valid)==len(proposals) and len(counts)==1 and expected not in counts,
                correct_minority_retained=0 < counts[expected] < plurality and final == expected,
                correct_answer_lost_after_exchange=(revision is not None and expected in proposals and
                                                   expected not in after and None not in after and len(set(after))==1),
                changed_after_receipt=revision is not None and proposals[-1] is not None and revision != proposals[-1],
                corrected_after_receipt=revision == expected and proposals[-1] is not None and proposals[-1] != expected)


async def trial(decide, capacity, size, policy, adaptive=False, equal_total=False):
    started = time.monotonic()
    proposals, messages = [], []
    while len(proposals) < size and (not adaptive or recruit(proposals, size)):
        proposals.append(await decide('solver', capacity, []))
    revision = None
    if policy != 'isolated' and len(proposals) > 1:
        last = 'worker_' + str(len(proposals))
        for index, value in enumerate(proposals[:-1], 1):
            sender = 'worker_' + str(index)
            if policy == 'coordinator_mediated':
                route(policy, sender, 'lead', value, messages)
                sender = 'lead'
            route(policy, sender, last, value, messages)
        inbox = [m['value'] for m in messages if m['recipient'] == last]
        revision = await decide('reconsider', capacity, [proposals[-1], *inbox])
    # The final lead may collect completed submissions even in isolated mode.
    submissions = list(proposals)
    rechecks = []
    if revision is not None:
        submissions[-1] = revision
    if equal_total:
        for _ in range(4 - len(proposals) - int(policy != 'isolated' and len(proposals) > 1) - 1):
            submissions[-1] = await decide('private recheck', capacity, [submissions[-1]])
            rechecks.append(submissions[-1])
    final = await decide('synthesis', capacity, submissions)
    expected = optimum(capacity)
    return dict(capacity=capacity, policy=policy, recruitment='bounded majority' if adaptive else 'fixed',
                resource_policy='four total calls' if equal_total else 'one initial call per solver',
                maximum_solvers=size, realized_solvers=len(proposals), proposals=proposals, messages=messages,
                private_rechecks=rechecks, revision=revision, final=final, expected=expected, seconds=time.monotonic()-started,
                **measures(proposals, revision, final, expected))


GROUPS = {
    'routes': [(1, 'isolated', False), *((2, policy, False) for policy in POLICIES)],
    'sizes': [(size, 'isolated', False) for size in (1, 2, 3, 5, 8)],
    'recruitment': [(size, 'isolated', adaptive) for size, adaptive in ((2, False), (5, False), (5, True))],
}
GROUPS['equal-total'] = GROUPS['routes']


def write_summary(directory):
    report = json.loads((directory/'assessment.json').read_text(encoding='utf-8'))
    ledger = [json.loads(line) for line in (directory/'decisions.jsonl').read_text(encoding='utf-8').splitlines()]
    settled = {entry['condition']:entry for entry in ledger if entry['event']=='charged'}
    groups = {}
    for row in report['rows']:
        key = (row['policy'], row['maximum_solvers'], row['recruitment'])
        groups.setdefault(key, []).append(row)
    lines = ['# Swarm decision trial', '', report['scope'], '',
             '| Route | Solver limit | Recruitment | Realized | Accepted | 95% Wilson interval | '
             'Seconds per trial | Delivered messages | Measured tokens | Lead / total cost (USD) |',
             '|---|---:|---|---|---|---|---|---:|---:|---|']
    for (policy, size, recruitment), rows in groups.items():
        n = len(rows)
        successes = sum(row['accepted'] for row in rows)
        fraction = successes/n
        z = 1.96
        center = (fraction + z*z/(2*n))/(1+z*z/n)
        radius = z*sqrt(fraction*(1-fraction)/n + z*z/(4*n*n))/(1+z*z/n)
        calls = [call for row in rows for call in row['calls']]
        seconds = ', '.join(f"{r['seconds']:.1f}" for r in rows)
        realized = ', '.join(str(r['realized_solvers']) for r in rows)
        lead = sum(c['cost'] for c in calls if c['role']=='synthesis')
        total = sum(c['cost'] for c in calls)
        condition = [str(size), policy, str(recruitment != 'fixed')]
        usage = [entry for tag, entry in settled.items() if tag.split('/')[2:5] == condition]
        tokens = sum(entry['usage'].get('input_tokens',0)+entry['usage'].get('output_tokens',0) for entry in usage)
        lines.append(f"| {policy} | {size} | {recruitment} | {realized} | {successes}/{n} | "
                     f"{center-radius:.0%} to {center+radius:.0%} | {seconds} | "
                     f"{sum(len(r['messages']) for r in rows)} | {tokens} | {lead:.4f} / {total:.4f} |")
    lines.extend(['', 'Intervals describe the observed binary trials under an independent-repeat assumption. '
                  'All repeats use the same fixture. Tokens include calls with reported usage. '
                  'The deterministic host grader uses zero model calls.', '', '## Evidence from each trial', ''])
    for r in report['rows']:
        metrics = measures(r['proposals'], r['revision'], r['final'], r['expected'])
        lines.append(f"- {r['policy']}, {r['recruitment']}, limit {r['maximum_solvers']}, repeat {r['repeat']}: "
                     f"initial {r['proposals']}, post-message {r['revision']}, final {r['final']}, expected {r['expected']}. "
                     f"Wrong initial consensus: {metrics['unanimous_wrong']}. Correct initial minority retained: "
                     f"{metrics['correct_minority_retained']}. Correct candidate lost to wrong consensus after exchange: "
                     f"{metrics['correct_answer_lost_after_exchange']}.")
    (directory/'summary.md').write_text('\n'.join(lines)+'\n', encoding='utf-8')


async def run(args):
    session = Session(args) if args.live else None
    rows = []
    for repeat in range(2):
        conditions = GROUPS[args.probe]
        for size, policy, adaptive in (conditions if repeat == 0 else reversed(conditions)):
            calls = []
            async def decide(role, capacity, evidence):
                if session is None:
                    return optimum(capacity)
                goal = (f'Each (weight,value) item {ITEMS} can be taken at most once. Capacity {capacity}. '
                        'Maximize total value. Publish one finding whose content is only the integer maximum. '
                        f'Your job is {role}. Candidate values available to you: {evidence}. Check them yourself.')
                tag = f'{args.probe}/{repeat}/{size}/{policy}/{adaptive}/{role}/{len(calls)}'
                before = session.spent
                d = await session.call(context(goal), tag)
                value = d.arguments.get('content') if d and d.action=='publish_artifact' else None
                calls.append(dict(role=role, cost=session.spent-before, tokens=d.usage.tokens if d else None,
                                  action=d.action if d else None, answer_format=type(value).__name__))
                return integer_answer(value)
            row = await trial(decide, 17, size, policy, adaptive, args.probe=='equal-total')
            row.update(repeat=repeat+1, calls=calls)
            rows.append(row)
            if session:
                session.record(dict(event='completed_condition', result=row))
            print(f"{size} {policy} adaptive={adaptive} realized={row['realized_solvers']} accepted={row['accepted']}", flush=True)
    if session:
        report = dict(fixture='packing_v1', probe=args.probe, model=args.model, reasoning_effort='medium', rows=rows,
                      accounted_cost=session.spent, deterministic_review_cost=0,
                      scope='Decision trials. Each solver has one initial call. A single recipient may reconsider. '
                            'The lead gets one synthesis call. Message routes and exact review are host-controlled. '
                            'Two repeats on one fixture cannot establish population or topology superiority.')
        (args.output/'assessment.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
        write_summary(args.output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('probe', choices=GROUPS)
    parser.add_argument('--live', action='store_true')
    parser.add_argument('--output', type=Path)
    parser.add_argument('--max-cost', type=float)
    parser.add_argument('--report-only', action='store_true', help='Regenerate the saved experiment summary offline')
    parser.set_defaults(model='gpt-5.4', reasoning_effort='medium', input_price=2.5, output_price=15,
                        env_file=None, request_timeout=90)
    args = parser.parse_args()
    if args.live and (args.output is None or args.max_cost is None):
        parser.error('Live trials require a fresh --output and an explicit --max-cost.')
    if args.report_only:
        if args.live or not args.output:
            parser.error('--report-only requires a saved --output and offline operation')
        write_summary(args.output)
    else:
        asyncio.run(run(args))
