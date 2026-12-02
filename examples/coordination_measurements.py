"""Compare saved observations by experiment. Reads local results and spends no API credit."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path

from examples.programming_scorecard import scorecard


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def report(forks, program, population, review_directories):
    card=scorecard(program)
    lines=['# Coordination measurements','',
           '## Context inheritance','',
           '| Case | Inherit parent facts | Result | Worker calls | Archive reads | Cost (USD) |',
           '|---|---|---|---:|---:|---:|']
    for r in read(forks/'assessment.json'):
        if not r['integrity']:
            raise ValueError('Fork study reports a failed integrity check')
        lines.append(f"| {r['case']} | {r['fork']} | {r['status']} | {r['calls']} | {r['reads']} | {r['cost']['external_cost']:.5f} |")
    reads=card['worker_reads']
    lines+=['','## Communication and repeated reads','',
            f"{card['peer_delivered']} of {card['peer_sent']} direct peer messages arrived. "
            f"Workers made {reads['successful_reads']} reads of {reads['distinct_file_versions']} exact file versions. "
            f"{reads['same_worker_rereads']} were same-worker rereads and {reads['additional_worker_first_reads']} "
            f"were first reads by an additional worker. The final host check was {card['host_check'] or 'unconfirmed'}.",
            '', 'These counts describe access to information. A repeated read can support independent review.',
            '', '## Review calibration','']
    for folder in review_directories:
        results=read(folder/'results.json')
        counts=Counter(r['classification'] for r in results['rows'])
        exact=sum(r['classification']!='inconclusive' and r.get('criterion_assessment_exact') is True for r in results['rows'])
        lines.append(f"- {folder.name}: {dict(counts)}, exact criterion findings {exact}/{len(results['rows'])}.")
    sizes=defaultdict(list)
    for r in read(population/'assessment.json')['rows']:
        if r['recruitment']=='fixed' and r['policy']=='isolated':
            sizes[r['realized_solvers']].append(r)
    lines+=['','## Population size','','| Solvers | Accepted | Elapsed seconds across repeats | Model cost across repeats (USD) |',
            '|---:|---|---:|---:|']
    for size,rows in sorted(sizes.items()):
        cost=sum(c['cost'] for row in rows for c in row['calls'])
        lines.append(f"| {size} | {sum(r['accepted'] for r in rows)}/{len(rows)} | {sum(r['seconds'] for r in rows):.1f} | {cost:.5f} |")
    lines+=['','The cohorts use different tasks. Only matched conditions within one cohort support a direct comparison.']
    return '\n'.join(lines)+'\n'


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('forks','program','population'):
        p.add_argument('--'+key,type=Path,required=True)
    p.add_argument('--review',type=Path,action='append',required=True)
    p.add_argument('--output',type=Path)
    args=p.parse_args()
    rendered=report(args.forks,args.program,args.population,args.review)
    if args.output:
        with args.output.open('x',encoding='utf-8') as stream:
            stream.write(rendered)
    else:
        print(rendered)
