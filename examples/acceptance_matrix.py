"""Free cross-family acceptance controls. Run from a checkout with the versions Docker image."""
import asyncio
from copy import deepcopy
import json
from tempfile import TemporaryDirectory

from aawf.acceptance_profiles import RELEASE_SORT_CHECKS
from aawf.sandbox import DockerPython, sandbox_status
from aawf.tools import FileWorkspace
from examples.writing_brief import assess, SOURCES


# Source IDs must support the specific claim, even when every cited ID exists.
PASSAGES = {'bulletin-1':'Monday: 12 units dispatched, delivery not verified.',
            'receipt-2':'Tuesday: warehouse signed for 9 units from that dispatch.'}
EXPECTED = {'dispatched':(12,'bulletin-1'), 'received':(9,'receipt-2')}


def evidence_check(rows):
    return isinstance(rows,dict) and set(rows)==set(EXPECTED) and all(
        isinstance(rows[k],dict) and rows[k]=={'units':v,'source':ref}
        and type(rows[k]['units']) is int for k,(v,ref) in EXPECTED.items())


async def controls():
    outcomes = []
    def record(family, case, accepted, expected):
        outcomes.append(dict(family=family,case=case,host_accepted=accepted,expected=expected,
                             model_review='unmeasured',human_review='unmeasured'))
        if accepted != expected:
            raise AssertionError(f'{family}/{case}: expected {expected}, got {accepted}')
    state = sandbox_status('versions')
    if not state['ready']:
        raise ValueError(state['message'])
    with TemporaryDirectory() as directory:
        ws = FileWorkspace(directory)
        runner = DockerPython(ws,state['image_id'],state['execution_environment'])
        for family,case,sort,output,expected in [
            ('code','reference','sorted(values,key=Version)',['1','2','10'],True),
            ('code','lexical sort','sorted(values)',['1','2','10'],False),
            ('documentation','accurate worked example','sorted(values,key=Version)',['1','2','10'],True),
            ('documentation','stale worked example','sorted(values,key=Version)',['1','10','2'],False)]:
            ws.write('releases.py','from packaging.version import Version\ndef ordered(values): return '+sort+'\n')
            ws.write('README.md','```json\n'+json.dumps({'input':['10','2','1'],'output':output})+'\n```\n')
            result = await runner.run_check(RELEASE_SORT_CHECKS)
            if not result['success'] and 'AssertionError' not in result.get('stderr',''):
                raise ValueError('The independent Docker check could not establish a behavioral verdict.')
            record(family,case,result['success'],expected)
    correct = {k:{'units':v,'source':ref} for k,(v,ref) in EXPECTED.items()}
    swapped = deepcopy(correct)
    swapped['received']['source'] = 'bulletin-1'
    record('research','dispatch and receipt supported',evidence_check(correct),True)
    record('research','real citation for the wrong claim',evidence_check(swapped),False)
    memo = dict(venue='Harbor',seats=90,total_cost_usd=640,sources=list(SOURCES),
        memo='Chair: Harbor seats 90 for $640 (quotes.tsv; request.md). Maple seats only 80. Union is unavailable. '
             'Harbor has a provisional hold; ask the coordinator to check the microphone before signing (updates.rst).')
    for label,data,expected in [('feasible decision',memo,True),('incorrect combined fee',{**memo,'total_cost_usd':550},False)]:
        record('writing',label,assess(None,[{'type':'decision_memo','content':data}]) is True,expected)
    return outcomes


if __name__ == '__main__':
    print(json.dumps(asyncio.run(controls()),indent=2))
