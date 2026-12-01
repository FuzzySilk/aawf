"""Source-grounded decision memo fixture. Default execution checks controls without using the API."""
import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path

from aawf import Budget, Controller, Task
from aawf.config import openai_settings
from aawf.project_inputs import reference_documents
from aawf.providers import OpenAIProvider
from aawf.store import Store
from aawf.trace import export_trace


SOURCES = {
    'request.md': 'Coordinator, 12 March: seat 84 people on 18 May. Maximum room and cleaning charge combined: $700. All venues require step-free access. Write to the volunteer chair.',
    'quotes.tsv': 'venue\tseats\troom_fee_usd\tcleaning_usd\tstep_free\nHarbor\t90\t550\t90\tyes\nMaple\t80\t390\t60\tyes\nUnion\t100\t620\t70\tyes',
    'updates.rst': '15 March update\n===============\nUnion is unavailable on 18 May. Harbor can hold that date pending a signed booking. Its microphone availability is unconfirmed. The coordinator should ask Harbor before signing.',
}
GOAL = """Write a decision memo to the volunteer chair using the three shared reference documents.
Publish one decision_memo artifact. Its content is an object with venue (name), seats (integer),
total_cost_usd (integer), sources (list of the filenames used), and memo (the complete text).
In the memo recommend a feasible venue, show the combined fee, distinguish an available hold
from a confirmed booking, explain why each alternative fails, and assign the outstanding
microphone question. Cite filenames next to the claims they support. Keep the memo under
220 words. Obtain independent review of the exact artifact."""
CRITERIA = ('The venue, seat count and combined price meet the written attendance, accessibility, date and budget constraints.',
            'The memo explains both rejected alternatives and uses the dated correction when assessing availability.',
            'The chair can distinguish the provisional hold from a booking and identify who should check the microphone before signing. Cite all three source documents.')


def assess(task, artifacts):
    memos = [a['content'] for a in artifacts if a['type'] == 'decision_memo']
    if len(memos) != 1 or not isinstance(memos[0], dict):
        return 'Select exactly one decision_memo object'
    data = memos[0]
    if (data.get('venue') != 'Harbor' or type(data.get('seats')) is not int or data['seats'] != 90 or
            type(data.get('total_cost_usd')) is not int or data['total_cost_usd'] != 640):
        return 'Check venue, capacity and combined fees against the sources'
    text = data.get('memo')
    if not isinstance(text, str) or len(text.split()) > 220:
        return 'Provide a memo of at most 220 words'
    sources = data.get('sources')
    if not isinstance(sources, list) or not all(isinstance(name, str) for name in sources) or set(sources) != set(SOURCES):
        return 'List all and only the supplied sources'
    if any(term.casefold() not in text.casefold() for term in [*SOURCES, 'Maple', 'Union', 'Harbor', '640', 'microphone']):
        return 'Include the named alternatives, combined price, microphone question and source citations in the memo'
    return True


def controls():
    content = dict(venue='Harbor', seats=90, total_cost_usd=640, sources=list(SOURCES),
        memo='Chair, choose Harbor. Its step-free 90 seats cover the 84 requested (request.md, quotes.tsv). '
             'The combined fee is $640. Maple seats only 80. Union is unavailable on 18 May. Harbor offers a provisional hold. '
             'The coordinator should confirm the microphone before signing (updates.rst).')
    for key, value in [(None, None), ('venue','Union'), ('seats',80), ('total_cost_usd',550),
                       ('sources',['request.md','quotes.tsv']), ('memo','Reserve Harbor.')]:
        candidate = deepcopy(content)
        if key:
            candidate[key] = value
        assert (assess(None, [dict(type='decision_memo', content=candidate)]) is True) == (key is None)
    print('Reference memo passed and five defective controls were rejected.')


def save_memo(result, directory):
    if result['status'] == 'completed' and result['verified']:
        selected = result['answer_or_artifact']['artifacts']
        if assess(None, selected) is not True:
            raise ValueError('Selected memo failed the fixture checks')
        memo = next(a['content']['memo'] for a in selected if a['type'] == 'decision_memo')
        (directory/'memo.md').write_text('# Venue decision for the volunteer chair\n\n' + memo + '\n', encoding='utf-8')


async def trial(args):
    if not 0 < args.max_cost <= 2:
        raise ValueError('Supply a positive total cap up to $2')
    provider = OpenAIProvider(**openai_settings(args))
    task = Task(GOAL, CRITERIA, context={'reference_documents':reference_documents(SOURCES), 'artifact_only':True},
                budget=Budget(max_agents=3, max_steps_per_agent=16, max_external_cost=args.max_cost,
                              max_tokens=350000, max_output_tokens=4096, max_wall_time=480))
    args.output.mkdir(parents=True, exist_ok=False)
    store = Store(args.output/'trace.sqlite')
    try:
        result = await Controller(task, provider, store, acceptance=assess).run()
        (args.output/'result.json').write_text(json.dumps(result.to_dict(),indent=2),encoding='utf-8')
        save_memo(result.to_dict(), args.output)
        export_trace(store,result.task_id,args.output/'trace.html')
        print(f'Status {result.status}, verified {result.verified}, accounted cost {result.cost["external_cost"]:.6f}')
        return int(result.status != 'completed' or not result.verified)
    finally:
        store.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--live',action='store_true')
    parser.add_argument('--max-cost',type=float,default=1)
    parser.add_argument('--output',type=Path,default=Path('runs/writing_brief'))
    parser.set_defaults(model='gpt-5.4', reasoning_effort='medium', request_timeout=90,
                        input_price=2.5, output_price=15, env_file=None)
    args = parser.parse_args()
    controls()
    if args.live:
        raise SystemExit(asyncio.run(trial(args)))
