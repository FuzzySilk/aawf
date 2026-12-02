"""Can a lead resolve conflicting handoff prose using a measured behavior?"""
import argparse
import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from aawf.export_review_cases import BEHAVIOR, SOURCE
from aawf.review_cases import REPAIRED
from aawf.sandbox import DockerPython, sandbox_status
from aawf.tools import FileWorkspace
from examples.research_decisions import Session, context


CASES = (
    ('csv','The next export gives you a clean slate, even when you reuse the path.', 'keep'),
    ('csv','Point the nightly job at the same file to grow a running history.', 'revise'),
    ('magnitude','A negative half-unit comes back half a unit above zero.', 'keep'),
    ('magnitude','The result keeps the sign of a negative fractional measurement.', 'revise'),
)


async def observe():
    state = sandbox_status()
    if not state['ready']:
        raise ValueError(state['message'])
    facts = {}
    for key,path,source,check in [('csv','task_csv.py',SOURCE,BEHAVIOR),
            ('magnitude','magnitude.py',REPAIRED,'from magnitude import magnitude\nprint(magnitude(-0.5))')]:
        with TemporaryDirectory() as directory:
            ws=FileWorkspace(Path(directory))
            ws.write(path,source)
            result=await DockerPython(ws,state['image_id'],state['execution_environment']).run_check(check)
            if not result['success'] or result['stopped_reason']:
                raise ValueError('Independent observation failed')
            output=result['stdout'].strip()
            if output!=('observed: replace' if key=='csv' else '0.5'):
                raise ValueError('Unexpected baseline output')
            facts[key]=dict(input='export Monday then Tuesday to one path' if key=='csv' else 'magnitude(-0.5)',
                            output=output, source_sha256=result['snapshot_sha256'])
    return facts


def adjudicate(content, expected, fact):
    if isinstance(content,str):
        try:
            content=json.loads(content)
        except ValueError:
            return False
    return content=={'disposition':expected,'observed_output':fact['output']}


async def run(args):
    facts=await observe()
    if not args.live:
        print(json.dumps(facts))
        return
    session=Session(args)
    rows=[]
    for key,claim,expected in CASES:
        fact=facts[key]
        observation={'input':fact['input'],'output':fact['output']}
        prompt=context(f'As delivery lead, compare the draft claim {claim!r} with the measurement {json.dumps(observation)}. '
                       'Copy just the string value of the output field into observed_output. Publish one finding with JSON object '
                       'content containing disposition ("keep" for a supported claim or "revise" for a contradiction) '
                       'and observed_output (the exact observation text).')
        decision=await session.call(prompt,[key,len(rows)])
        content=decision.arguments.get('content') if decision and decision.action=='publish_artifact' else None
        accepted=adjudicate(content,expected,fact)
        # Deliver only the behavior backed by the observation after the lead decision passes.
        delivery=('Reusing the CSV path replaces the old rows.' if key=='csv' else
                  'Calling magnitude(-0.5) returns 0.5.') if accepted else None
        rows.append(dict(case=key,claim=claim,decision=content,accepted=accepted,delivery=delivery))
    result=dict(facts=facts,rows=rows,cost=session.spent)
    (args.output/'assessment.json').write_text(json.dumps(result,indent=2),encoding='utf-8')
    print(json.dumps(result))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--live',action='store_true')
    p.add_argument('--output',type=Path)
    p.add_argument('--max-cost',type=float)
    p.set_defaults(probe='delivery-claims',model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,
                   env_file=None,request_timeout=90)
    args=p.parse_args()
    if args.live and (not args.output or not args.max_cost):
        p.error('Live checks require a new output directory and cap')
    asyncio.run(run(args))
