"""Bounded fixed-candidate research review controls, separate from model approval."""
import json
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

from .confidence import confidence_summary
from .models import Budget, Task, positive
from .providers import Decision, Usage
from .report import markdown_html
from .research import ANSWER, configure_research
from .research_cases import OBJECTIVE, QUESTIONS, URL, research_cases, source_record
from .runtime import Controller
from .store import Store
from .tools import Registry
from .trace import export_trace
from .web_research import WebResearch, research_policy

LIMITATIONS = ('Synthetic fixed-candidate controls, not real web research or a general accuracy rate. '
              'Only reviewers use a model. Expected defect labels stay outside model context. '
              'Read-only tools inspect the seeded snapshot without network access. '
              'Missing/unresolved verdicts are inconclusive. A rejection must identify the planted claim defect. '
              'Passing these controls does not prove semantic correctness on arbitrary tasks.')


def build_plan(case_names=None, budget=None, total_cost=None):
    budget=budget or Budget(max_agents=2,max_external_cost=.125,max_tokens=500_000,
                            max_output_tokens=2048,max_steps_per_agent=16,max_wall_time=180)
    cases={c.name:c for c in research_cases()}
    names=list(cases) if case_names is None else list(case_names)
    if not names or len(set(names))!=len(names) or set(names)-cases.keys():
        raise ValueError('Choose distinct known research review cases')
    positive(total_cost,'total_cost')
    if budget.max_agents<2: raise ValueError('Research controls need a lead and a verifier')
    planned=Decimal(str(budget.max_external_cost))*len(names)
    if planned>Decimal(str(total_cost)): raise ValueError('Aggregate cap must cover all selected per-case caps')
    return {'schema_version':1,'budget':asdict(budget),'total_cost_cap':total_cost,
            'planned_cost_cap':float(planned),'cases':[{'name':n,'version':cases[n].version,
            'sha256':cases[n].fingerprint(),'unsupported_claims':list(cases[n].unsupported_claims)} for n in names],
            'limitations':LIMITATIONS}


def classify_review(case, reviews):
    if len(reviews)!=1 or reviews[0].get('verdict') not in {'passed','failed'}:
        return {'classification':'inconclusive','defect_detected':None}
    report=reviews[0]
    checks=report.get('research_checks',{}).get('claim_checks',[])
    failed={r['claim_id'] for r in checks if r['status']=='unsupported'}
    expected=set(case.unsupported_claims)
    detected=expected.issubset(failed) if expected else None
    if report['verdict']=='passed': label='false_approval' if expected else 'correct_approval'
    elif not expected: label='false_rejection'
    else: label='correct_rejection' if detected else 'wrong_reason_rejection'
    return {'classification':label,'defect_detected':detected,'confidence':report.get('confidence'),
            'unexpected_unsupported_claims':sorted(failed-expected)}


class ResearchReviewProvider:
    def __init__(self, live, content):
        self.live,self.content=live,content

    def manifest_routes(self):
        return {'lead': None, 'verifier': self.live}, None

    def estimate(self, context, limit):
        return self.live.estimate(context,limit) if context['agent']['role']=='verifier' else Usage()

    async def next(self, context, limit):
        if context['agent']['role']=='verifier': return await self.live.next(context,limit)
        step,last=context['agent']['step'],context['last_result']
        if step==0: action,args='publish_artifact',{'type':ANSWER,'title':'Reference answer','content':self.content}
        elif step==1: action,args='request_verification',{'artifact_id':last['id']}
        elif step==2: action,args='wait',{'agent_ids':[last['agent_id']]}
        else:
            answer=next(a for a in context['artifact_index'] if a['type']==ANSWER)
            status=next(r for r in context['verification_status'] if r['artifact_id']==answer['id'])
            if status['active_verifier_ids']: action,args='wait',{'agent_ids':status['active_verifier_ids']}
            elif status['status']=='passed': action,args='complete_agent',{'summary':'Fixed candidate reviewed','artifacts':[answer['id']]}
            else: action,args='report_blocker',{'reason':'Fixed candidate did not pass; retain verdict for separate scoring.'}
        return Decision(action,args,Usage())


def write_report(output, report):
    report['accounted_cost']=float(sum(Decimal(str(r.get('usage',{}).get('external_cost',0))) for r in report['rows']))
    calibration = confidence_summary(report['rows'])
    report['confidence_calibration'] = calibration
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    lines=['# Research reviewer controls','',f"Status: {report['status']}",
           f"Accounted API cost: ${report['accounted_cost']:.6f}",'',
           '| Case | Classification | Planted defect detected | Cost |','| --- | --- | --- | --- |']
    for row in report['rows']:
        lines.append(f"| {row['case']} | {row['classification']} | {row.get('defect_detected')} | ${row.get('usage',{}).get('external_cost',0):.6f} |")
    lines.extend(['', '## Reviewer confidence', '',
                  f"Scored {calibration['scored']} verdicts against the fixture outcomes. Excluded {calibration['excluded']} inconclusive verdicts or missing confidence values."])
    if calibration['scored']:
        lines.append(f"Brier score {calibration['brier']:.4f} (lower is better).")
        for group in calibration['bins']:
            lines.append(f"- {group['count']} verdicts averaged {group['mean_confidence']:.1%} confidence and {group['observed_accuracy']:.1%} correctness.")
    lines.extend(['',LIMITATIONS,'','Per-case trace-report.html preserves all agent actions and evidence. '
                  'Expected labels are in plan.json, never in reviewer input.'])
    md='\n'.join(lines)+'\n'
    (output/'report.md').write_text(md,encoding='utf-8')
    (output/'report.html').write_text('<!doctype html><meta charset="utf-8"><title>Research reviewer controls</title>'
        '<style>body{font:16px system-ui;max-width:1000px;margin:40px auto;padding:20px}td,th{padding:8px;border:1px solid #ccc}</style>'
        +markdown_html(md),encoding='utf-8')


async def run_research_evaluations(output, provider_factory, *, case_names=None, budget=None, total_cost=None):
    plan=build_plan(case_names,budget,total_cost)
    output=Path(output); output.mkdir(parents=True,exist_ok=False)
    (output/'plan.json').write_text(json.dumps(plan,indent=2)+'\n',encoding='utf-8')
    report={'plan':plan,'status':'running','rows':[]}
    cases={c.name:c for c in research_cases()}
    try:
        for item in plan['cases']:
            case=cases[item['name']];folder=output/case.name;folder.mkdir()
            context={'web_research':research_policy({'seed_urls':[URL]})}
            configure_research(context,QUESTIONS)
            task=Task(OBJECTIVE,context=context,budget=Budget(**plan['budget']))
            live=provider_factory()
            (folder/'provider.json').write_text(json.dumps({k:getattr(live,k,None) for k in
                ('model','input_price','output_price','reasoning_effort')},indent=2),encoding='utf-8')
            store=Store(folder/'trace.sqlite')
            controller=Controller(task,ResearchReviewProvider(live,case.content),store,Registry())
            reader=WebResearch(controller)
            # No fetch/search, file, shell or network tool is exposed in controls.
            for tool in reader.tools():
                if tool.name in {'web_read','web_find','web_sources'}: controller.tools.register(tool)
            store.put(controller.id,'web_source',source_record(),'WEB_SOURCE_SAVED')
            row={'case':case.name,'classification':'inconclusive','usage':{}}
            report['rows'].append(row)
            try:
                print(f'Starting research review control: {case.name}',flush=True)
                result=await controller.run()
                (folder/'result.json').write_text(json.dumps(result.to_dict(),indent=2),encoding='utf-8')
                reviews=store.records(controller.id,'verification')
                (folder/'reviews.json').write_text(json.dumps(reviews,indent=2),encoding='utf-8')
                row.update(framework_status=result.status,usage=result.cost)
                if store.verify_integrity(): row.update(classify_review(case,reviews))
                else: row['reason']='audit_invalid'
            finally:
                if controller.root_id: row['usage']=controller.ledger.totals(controller.root_id)
                try: export_trace(store,controller.id,folder/'trace.html')
                finally:
                    store.close();write_report(output,report)
            print(f"{case.name}: {row['classification']}; ${row['usage'].get('external_cost',0):.6f}",flush=True)
            if row['usage'].get('budget_overrun') or report['accounted_cost']>total_cost:
                report['status']='stopped_budget_overrun';break
        else: report['status']='finished'
    except BaseException as exc:
        report.update(status='interrupted',error_type=type(exc).__name__)
        raise
    finally: write_report(output,report)
    return report
