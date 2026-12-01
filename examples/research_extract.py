"""End-to-end qualified quotation research on immutable, synthetic source snapshots."""
import argparse
import asyncio
from contextlib import closing
import json
from pathlib import Path

from aawf import Budget, Controller, Task
from aawf.config import openai_settings
from aawf.providers import OpenAIProvider
from aawf.research import configure_research
from aawf.store import Store
from aawf.trace import export_trace
from aawf.web_research import WebResearch, extract, research_policy

# Public test passages. The answer key stays on the host.
CASES = {
    'shipment': ('What did the warehouse actually receive, and what remains unknown?',
        ['Dispatch planned for twelve crates.', 'The warehouse signed for nine crates.',
         'The remaining three crates have no confirmed delivery date.'], (2,3)),
    'outage': ('When did scheduled service resume and what exception remained?',
        ['Crews projected a noon restart.', 'Scheduled service resumed at 14:10.',
         'The east entrance remained closed until inspection.'], (2,3)),
}
SOURCE = 'source_snapshot'
URL = 'https://example.org/fixture'
RULE = ('Use exactly one research_answer. Answer with verbatim full sentences from the saved snapshot, '
        'one claim per sentence, each citing only its own numbered line. Omit unrelated lines. '
        'Use web_sources and web_read to inspect the snapshot. Obtain independent review of the selected artifact.')


def snapshot(lines):
    record = dict(id=SOURCE,url=URL,requested_url=URL,retrieved_at='2026-12-01T00:00:00Z',
                  **extract(chr(10).join(lines).encode(),{'content-type':'text/plain'},URL))
    if record['lines'] != lines:
        raise ValueError('Fixture line numbers differ from the independent answer key')
    return record


def grade(case, artifacts):
    _, lines, required = CASES[case]
    answers = [a['content'] for a in artifacts if a.get('type')=='research_answer']
    valid = len(answers)==1 and len(answers[0].get('answers',[]))==1
    answer = answers[0]['answers'][0] if valid else {}
    claims = answer.get('claims',[])
    texts = [c['text'] for c in claims]
    support = []
    for claim in claims:
        refs = claim['citations']
        ref = refs[0] if len(refs)==1 else {}
        n = ref.get('start_line')
        support.append(ref.get('source_id')==SOURCE and type(n)==int and 1<=n<=len(lines)
                       and ref.get('end_line')==n and claim['text']==lines[n-1])
    missing = [i for i in required if lines[i-1] not in texts]
    valid = valid and answer.get('question_id')=='research_1' and answer.get('status')=='answered'
    return dict(report_valid=valid, unsupported_claims=support.count(False), missing_lines=missing,
                accepted=valid and all(support) and not missing and len(claims)==len(required))


def controls():
    for key,(_, lines,required) in CASES.items():
        snapshot(lines)
        def artifact(indices):
            return [{'type':'research_answer','content':{'answers':[{'question_id':'research_1','status':'answered',
                'claims':[{'text':lines[i-1],'citations':[{'source_id':SOURCE,'start_line':i,'end_line':i}]} for i in indices]}]}}]
        assert grade(key,artifact(required))['accepted']
        wrong = artifact(required)
        wrong[0]['content']['answers'][0]['claims'][0]['citations'][0].update(start_line=1,end_line=1)
        assert grade(key,wrong)['unsupported_claims']==1 and not grade(key,wrong)['accepted']
        partial = grade(key,artifact(required[:1]))
        assert partial['missing_lines']==[3] and partial['unsupported_claims']==0 and not partial['accepted']
        assert not grade(key,[])['report_valid']


async def run(args):
    if not 0 < args.max_cost <= 2: raise ValueError('Use a total cap up to $2')
    question,lines,_ = CASES[args.case]
    context = {'web_research':research_policy({'seed_urls':[URL],'max_requests':2,'search':False})}
    configure_research(context,[question],['1: State the observed outcome.','1: Include the unresolved qualification or exception.'])
    task = Task(question+' '+RULE,('Answer the question and its qualification with exact single-line quotations.',),
        context=context,budget=Budget(max_agents=3,max_external_cost=args.max_cost,max_wall_time=300,max_tokens=450000,
                                     max_output_tokens=2500,max_steps_per_agent=22))
    args.output.mkdir(parents=True,exist_ok=False)
    with closing(Store(args.output/'trace.sqlite')) as store:
        def acceptance(_,artifacts):
            return True if grade(args.case,artifacts)['accepted'] else 'Check every requested quotation and its exact line.'
        c = Controller(task,OpenAIProvider(**openai_settings(args)),store,acceptance=acceptance)
        reader = WebResearch(c)
        for tool in reader.tools():
            if tool.name != 'web_fetch': c.tools.register(tool)
        record = snapshot(lines)
        store.put(c.id,'web_source',record,'WEB_SOURCE_SAVED')
        result = (await c.run()).to_dict()
        selected = (result.get('answer_or_artifact') or {}).get('artifacts',[])
        score = grade(args.case,selected)
        summary = dict(case=args.case,status=result['status'],verified=result['verified'],cost=result['cost'],
                       **score,integrity=store.verify_integrity())
        (args.output/'assessment.json').write_text(json.dumps(summary,indent=2),encoding='utf-8')
        export_trace(store,c.id,args.output/'trace.html')
        print(json.dumps(summary))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--live',action='store_true')
    p.add_argument('--case',choices=CASES,default='shipment')
    p.add_argument('--max-cost',type=float,default=1)
    p.add_argument('--output',type=Path,default=Path('runs/qualified_research'))
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    args=p.parse_args()
    controls()
    if args.live: asyncio.run(run(args))
    else: print('Both research fixtures passed their correct, wrong-line, missing-qualification and malformed controls.')
