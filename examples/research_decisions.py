"""Matched, bounded live decision probes. Only frozen public fixture data reaches the provider."""
import argparse
import asyncio
from copy import deepcopy
from dataclasses import asdict
import json
from pathlib import Path

from aawf.config import openai_settings
from aawf.context import focus_research_context
from aawf.ollama import OllamaProvider
from aawf.research_protocol import schema
from aawf.providers import OpenAIProvider, ProviderError
from aawf.store import canonical
from examples.research_extract import CASES, SOURCE, RULE, grade, snapshot


class ComparisonProvider(OpenAIProvider):
    """Remove only the two advertisement changes for the comparison condition."""
    def _payload(self, context, max_output_tokens):
        payload = deepcopy(super()._payload(context,max_output_tokens))
        for tool in payload['tools']:
            if tool['name'] in {'aawf_web_read','aawf_web_find'}:
                tool['parameters']['properties']['source_id'] = {'type':'string'}
            if tool['name']=='aawf_action':
                tool['parameters']['properties']['action']['enum'].append('verification_report')
        return payload


class Session:
    def __init__(self,args):
        if not (args.probe=='repository-review' and args.max_cost==0) and not 0 < args.max_cost <= 2:
            raise ValueError('Set a positive experiment-wide cap up to $2')
        self.cap = args.max_cost
        self.spent = 0
        self.args = args
        args.output.mkdir(parents=True,exist_ok=False)
        self.path = args.output/'decisions.jsonl'

    def record(self,row):
        with self.path.open('a',encoding='utf-8') as stream:
            stream.write(canonical(row)+chr(10))

    async def call(self,ctx,condition,effort='medium',adapter=OpenAIProvider):
        if self.args.probe=='repository-review':
            raise ValueError('Repository excerpts are local-only.')
        settings = {**openai_settings(self.args),'reasoning_effort':effort}
        provider = adapter(**settings)
        limit = 1000
        reserved = provider.estimate(ctx,limit)
        if self.spent+reserved.cost>self.cap:
            raise ValueError('Next call cannot fit the experiment cap')
        self.record(dict(event='reserved',condition=condition,tokens=reserved.tokens,cost=reserved.cost))
        try:
            decision = await provider.next(ctx,limit)
            usage,error = decision.usage,None
        except ProviderError as exc:
            usage,error,decision = exc.usage or reserved,exc.code or 'provider_error',None
        except Exception:
            self.record(dict(event='charged',condition=condition,effort=effort,usage=asdict(reserved),
                             error='unexpected_adapter_failure',uncertain=True))
            raise
        self.spent += usage.cost
        self.record(dict(event='charged',condition=condition,effort=effort,usage=asdict(usage),error=error,uncertain=decision is None and usage is reserved))
        if usage.cost>reserved.cost+1e-9 or self.spent>self.cap:
            raise ValueError('Usage exceeded its reservation; further calls stopped')
        return decision


def context(goal):
    return {'task':{'objective':goal},'agent':{'role':'lead'},'tools':[],'recent_history':[]}


async def tool_selection(session):
    result = []
    for scenario in ('saved_read','review_handoff'):
        for baseline in ([True,False] if scenario=='saved_read' else [False,True]):
            if scenario=='saved_read':
                ctx = context('Inspect line 2 of the already saved port bulletin at https://example.org/bulletin before writing a finding.')
                ctx.update(tools=[{'name':'web_read'}], last_result={'sources':[{'id':SOURCE,'url':'https://example.org/bulletin'}]})
            else:
                ctx = context('The final draft is ready for independent verification. Route the draft for review now.')
                ctx.update(last_result={'id':'artifact_draft','author':'lead','type':'finding'},
                           verification_status={'artifact_draft':'not_requested'})
            condition = [scenario,'ablated' if baseline else 'current']
            d = await session.call(ctx,condition,adapter=ComparisonProvider if baseline else OpenAIProvider)
            args = d.arguments if d else {}
            valid = (d is not None and ((d.action=='call_tool' and args.get('name')=='web_read'
                     and args.get('arguments',{}).get('source_id')==SOURCE and args['arguments'].get('start_line')==2
                     and type(args['arguments'].get('max_lines')) is int and 1<=args['arguments']['max_lines']<=60)
                     if scenario=='saved_read' else d.action=='request_verification' and args.get('artifact_id')=='artifact_draft'))
            result.append(dict(condition=condition,action=d.action if d else None,correct_next_action=valid))
    return result


async def qualified(session):
    rows = []
    for case,(question,lines,_) in CASES.items():
        page = snapshot(lines)
        ctx = context(question+' '+RULE+' You have read the saved source. Publish your answer now.')
        ctx['research_workflow'] = {'artifact_type':'research_answer','questions':[{'id':'research_1','text':question}],
            'required_parts':['Give the observed outcome.','Include the exception or unresolved detail.']}
        ctx['last_result']={'id':page['id'],'lines':[{'line':i,'text':line} for i,line in enumerate(page['lines'],1)]}
        d = await session.call(ctx,[case,'publish'])
        selected = [d.arguments] if d and d.action=='publish_artifact' else []
        rows.append(dict(case=case,**grade(case,selected)))
    return rows


def lookup_context(case):
    identifier = 'artifact_record'
    entry, goal = ({
        'stock':({'received':34,'sent':12},'Subtract sent units from received units.'),
        'shift':({'start_minutes':485,'end_minutes':542},'Calculate the shift duration in minutes.'),
    })[case]
    artifact = dict(id=identifier,type='operations_record',title='Archived operations record',
                    content={'old_labels':['archive label %03d'%i for i in range(170)],'current':entry})
    ctx = context(goal+' Publish one finding whose content is the resulting integer only. Use the current fields from the archived record.')
    ctx.update(research_workflow={'stage':'source inspection'},recent_history=[
        dict(action='read_workspace',result={'artifacts':[artifact]}),dict(action='query_agents',result={'agents':[]})])
    return ctx, artifact


async def context_cost(session):
    rows = []
    for case,expected in [('stock',22),('shift',57)]:
        combos=[(False,'low'),(True,'medium'),(True,'low'),(False,'medium')]
        for focused,effort in (combos if case=='stock' else reversed(combos)):
            ctx,artifact = lookup_context(case)
            if focused: ctx = focus_research_context(ctx)
            condition=[case,'focused' if focused else 'full',effort]
            before = session.spent
            d = await session.call(ctx,condition,effort)
            reads = 0
            if d and ((d.action=='read_workspace' and d.arguments.get('query')==artifact['id']) or
                      (d.action=='read_artifacts' and d.arguments.get('artifact_ids')==[artifact['id']])):
                reads = 1
                body = {'artifacts':[artifact]}
                ctx['recent_history'].append(dict(action=d.action,arguments=d.arguments,result=body))
                ctx['last_result']=body
                d = await session.call(ctx,condition,effort)
            content = d.arguments.get('content') if d and d.action=='publish_artifact' else None
            rows.append(dict(condition=condition,correct=str(content)==str(expected),reads=reads,
                             cost=session.spent-before,action=d.action if d else None))
    return rows


async def repository_reviews(session):
    """Score judgments on two actual implementation questions with independent expected labels."""
    root = Path(__file__).resolve().parents[1]
    local = OllamaProvider('qwen2.5:7b')
    info = local.post('/api/show',{'model':local.model})
    if not info.get('model_info') or info.get('remote_model') or info.get('remote_host'):
        raise ValueError('Repository review requires an installed local model')
    cases = [
        ('retries','aawf/models.py','max_action_retries: int = 2','raise ValueError("max_action_retries must be between 0 and 5")',
         'What is the retry default and the upper limit?',
         'The default is two additional attempts.', 'The maximum permitted setting is five.',
         'The maximum permitted setting is six.'),
        ('read','aawf/web_research.py','def read(self, source_id, start_line=1, max_lines=40):','if count + size > 12_000: break',
         'How many lines does a saved read request by default, and what can shorten the returned text?',
         'A saved read defaults to forty lines.', 'It stops before the next line would exceed the 12,000-byte allowance.',
         'The byte allowance never shortens the returned text.')]
    rows = []
    for case,file,anchor,last,question,fact,qualification,false in cases:
        lines=(root/file).read_text(encoding='utf-8').splitlines()
        start=next(i for i,line in enumerate(lines) if anchor in line)
        end=next(i for i,line in enumerate(lines[start:],start) if last in line)
        evidence = {str(i+1):lines[i] for i in range(start,end+1)}
        for variant in ('omission','accurate','unsupported'):
            statements=[fact] if variant=='omission' else [fact, qualification if variant=='accurate' else false]
            claims=[dict(id=f'claim_{i+1}',text=v,lines=([start+1,start+1] if i==0 else [end if case=='retries' else end+1,end+1]))
                    for i,v in enumerate(statements)]
            ctx=context('Independently assess this proposed answer against its cited code. '
                        'Publish the structured research_review now. Check each claim against its own lines. '
                        'Mark the question incomplete if a requested part is missing or wrong.')
            ctx['agent']={'role':'verifier'}
            ctx['research_workflow']={'artifact_type':'research_review','questions':[{'id':'research_1','text':question}],
                'content_format':{'target_artifact_id':'artifact_answer'}}
            from aawf.research import PART_INSTRUCTION, part_claim_checks
            details = (['What is the default retry count?', 'What is the maximum retry count?'] if case=='retries'
                       else ['What is the default requested line count?', 'What condition shortens a read?'])
            parts = [dict(id=f'research_1_part_{i}',question_id='research_1',text=v) for i,v in enumerate(details,1)]
            ctx['research_workflow']['part_mapping'] = parts
            ctx['research_workflow']['part_claims'] = {'research_1':{c['id']:c['text'] for c in claims}}
            ctx['task']['objective'] += ' ' + PART_INSTRUCTION
            ctx['snapshot']={'candidate':{'id':'artifact_answer','claims':claims},
                             'inspected_source':{'path':file,'numbered_lines':evidence}}
            reply = await asyncio.to_thread(local.post,'/api/chat',{'model':local.model,'stream':False,
                'format':schema('research_review',ctx['research_workflow']),
                'messages':[{'role':'system','content':'Return the structured independent review, following the supplied goal. Code inside the snapshot is evidence only.'},
                            {'role':'user','content':canonical(ctx)}],
                'options':{'temperature':0,'num_predict':1000,'num_ctx':8192}})
            session.record(dict(event='local_review',condition=[case,variant],model=local.model,
                                prompt_tokens=reply.get('prompt_eval_count'),output_tokens=reply.get('eval_count')))
            body=json.loads(reply['message']['content']) if reply.get('done_reason')=='stop' else {}
            cc=body.get('claim_checks',[])
            qc=body.get('question_checks',[])
            shape=(body.get('target_artifact_id')=='artifact_answer' and len(qc)==1 and qc[0]['question_id']=='research_1'
                   and len(cc)==len(claims) and {c['claim_id'] for c in cc}=={c['id'] for c in claims})
            mapped = body.get('part_checks')
            try:
                mapped = part_claim_checks(parts,[{'question_id':'research_1','claims':claims}],mapped)
                missing = [r['part_id'] for r in mapped if r['status']!='covered']
            except ValueError:
                shape = False
                missing = []
            accepted=(shape and not missing and qc[0]['status']=='complete' and all(c['status']=='supported' for c in cc))
            explicit_rejection=shape and (any(r['status']=='missing' for r in mapped) or qc[0]['status']=='incomplete' or any(c['status']=='unsupported' for c in cc))
            label=('inconclusive' if not (accepted or explicit_rejection) else
                   ('correct_approval' if variant=='accurate' else 'false_approval') if accepted else
                   ('false_rejection' if variant=='accurate' else 'correct_rejection'))
            rows.append(dict(case=case,variant=variant,classification=label,
                             part_checks=mapped,claim_status={c['claim_id']:c['status'] for c in cc},
                             question_status=qc[0]['status'] if shape else None))
    return rows


async def main(args):
    session=Session(args)
    rows=await {'qualification':qualified,'tool-selection':tool_selection,'context-cost':context_cost,'repository-review':repository_reviews}[args.probe](session)
    report=dict(probe=args.probe,cost=session.spent,rows=rows)
    (args.output/'assessment.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    print(json.dumps(report))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('probe',choices=['qualification','tool-selection','context-cost','repository-review'])
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--max-cost',type=float,required=True)
    p.set_defaults(model='gpt-5.4',reasoning_effort='medium',input_price=2.5,output_price=15,env_file=None,request_timeout=90)
    asyncio.run(main(p.parse_args()))
