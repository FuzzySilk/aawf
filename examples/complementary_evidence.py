"""Public-input complementary investigations and conservative peer-use evidence."""
import hashlib
from dataclasses import replace
from pathlib import Path

from examples import swarm_schedule as schedule


INPUTS = {'jobs': schedule.JOBS, 'baseline_starts': {**schedule.REFERENCE, 'smoke':11},
          'deadline':16, 'maintenance':{'resource':'app','start':12,'finish':13}}
REFERENCE = {**schedule.REFERENCE, 'smoke':13, 'cutover':15}


def violations(starts, inputs):
    issues = schedule.violations(starts, inputs['jobs'], inputs['deadline'])
    if any(i['rule']=='shape' for i in issues): return issues
    window=inputs['maintenance']
    for job,spec in inputs['jobs'].items():
        if (spec['resource']==window['resource'] and
                max(starts[job],window['start']) < min(starts[job]+spec['duration'],window['finish'])):
            issues.append({'rule':'maintenance','job':job,'related_job':None})
    return issues


def check(kind, content, inputs):
    if kind=='deployment_plan':
        if (not isinstance(content,dict) or set(content)!={'starts','summary'} or
                not isinstance(content['summary'],str) or not content['summary'].strip()):
            return [{'rule':'plan_shape'}]
        return violations(content['starts'],inputs)
    if kind!='constraint_finding' or not isinstance(content,dict) or set(content)!={'rule','job','related_job','explanation'}:
        return [{'rule':'finding_shape'}]
    if not isinstance(content['explanation'],str) or not content['explanation'].strip():
        return [{'rule':'finding_explanation'}]
    witness={k:content[k] for k in ('rule','job','related_job')}
    return [] if witness in violations(inputs['baseline_starts'],inputs) else [{'rule':'unsupported_baseline_finding'}]


def contract(base):
    digest=hashlib.sha256(Path(__file__).read_bytes()+Path(schedule.__file__).read_bytes()).hexdigest()
    return replace(base,name='complementary_release',version=1,inputs=INPUTS,
        check_types=('deployment_plan','constraint_finding'),checker=check,implementation_sha256=digest,
        description='Check integer starts, dependencies, resource exclusivity, the app maintenance window and deadline; '
            'or check a structured baseline counterexample. This validates structured data, not every prose claim or causal peer influence.')


def task(base, contract):
    return replace(base,context={**base.context,'release_case':INPUTS,'candidate_contract':contract.descriptor()},
        organization=replace(base.organization,approaches=(
            'Construct a dependency-feasible proposal, then evaluate the peer constraint audit and account for its effect.',
            'Audit maintenance/resource constraints and send a checked concrete counterexample to the proposer promptly.')),
        acceptance_criteria=(
            'All seven jobs satisfy integer starts, dependencies, resource exclusivity, app maintenance [12,13), and deadline 16.',
            'Retain both completed worker reports and every submitted contribution, including rejected alternatives.',
            'Explain actual schedule changes and the effect or limits of peer evidence without inventing disagreement, influence or execution.'),
        objective='''Plan a fictional release with complementary investigations. All constraints are public in task.context.release_case; these are specialized approaches, not private information or independent blind trials.
Worker 1 (proposal): construct and check a feasible deployment_plan using all public rules. Worker 2 audits constraints in parallel. Inspect the actual checked audit artifact when it arrives, using read_artifacts. If it changes your proposal, publish and check the revised plan with the finding in evidence and explain exactly what changed. If your plan already satisfies it, say so honestly; a confirmation is not a correction. Cite useful findings in your accounted result. If an audit is still underway you may use one event-driven wait for that worker; do not poll or demand agreement. Do not invent an audit if none arrives.
Worker 2 (audit): inspect the supplied baseline for a concrete maintenance/resource counterexample. Publish constraint_finding with exactly {"rule":"maintenance" or "dependency" or "resource","job":"job ID","related_job":null for maintenance or a job ID for a pair,"explanation":"concrete interval arithmetic"}. Check it, then send the finding directly to Worker 1 using message_agent and artifact_refs while the proposer is active. You can audit the baseline immediately: do not wait for a proposal or a reply. Your useful result may be a partial or negative investigation; a full schedule is optional. Never manufacture a counterexample if the data do not support it.
Both workers: use host agent IDs/names. Publish exactly one investigation_report with actual work, findings, limitations, next_steps and a truthful candidate/partial/negative/inconclusive/blocked outcome. Retain your own artifacts and any peer finding used. Candidate reports require your own checked deployment_plan. Complete when your investigation is accounted; do not exchange acknowledgments indefinitely. A partial audit need not solve the whole schedule. For failed own candidates follow bounded correction guidance, not blind retries.
Lead: allow the two investigations and direct exchange, inspect both reports and supporting artifacts, and retain all submitted contributions in final evidence. Treat assertions as hypotheses. Use choose_recovery for reuse or a bounded follow-up when useful, never force a failure or follow-up. For an open follow-up submit actual candidate content with submit_candidate and close with finish_followup. Submit a separate final deployment_plan, request independent review of that exact artifact, wait and complete only after acceptance. Do not message completed workers, restart them or alter budgets. If direct exchange was missed, report that honestly and preserve the available work; lack of messaging alone does not invalidate an otherwise correct final plan.
Rules: non-preemptive jobs, nonnegative integer starts, predecessor finishes before dependent starts, no shared-resource overlap. The app resource is unavailable during [12,13); no app job may overlap that window. All jobs finish by 16. Intervals are half-open, so touching endpoints are allowed. Jobs, baseline and window are in release_case. deployment_plan content is exactly {"starts":{"each job ID":integer},"summary":"actual changes, evidence use and limits"}. This is planning inspection, not deployment execution.
Verifier: independently recalculate the final starts, maintenance window and deadline; inspect the cited contributions. Publish your own evidence and criterion-by-criterion review. Check explanations against the actual baseline. Do not equate messages or citations with causal influence; disclose unread evidence.''')


def record_reads(c, agent, action, arguments, result):
    if action in ('read_workspace','read_artifacts') and isinstance(result,dict) and 'error' not in result:
        c.emit('PEER_EVIDENCE_READ',{'artifact_ids':[a['id'] for a in result.get('artifacts',[])]},agent)


def peer_chains(events, agents, artifacts, final_ids, inputs=INPUTS):
    """Send/delivery/read/check/retention chronology; never a causal conclusion."""
    by_id={a['id']:a for a in artifacts}; workers={a['id'] for a in agents if a['role']=='worker'}
    seen=set(); pending=list(final_ids)
    while pending:
        ref=pending.pop()
        if ref not in seen: seen.add(ref); pending.extend(by_id.get(ref,{}).get('evidence',[]))
    published={e['payload']['record']['id']:i for i,e in enumerate(events) if e['event_type']=='ARTIFACT_CREATED'}
    checks=[(i,e['payload']['record']) for i,e in enumerate(events) if e['event_type']=='CANDIDATE_CHECK_COMPLETED']
    rows=[]
    for sent,e in enumerate(events):
        if e['event_type']!='MESSAGE_SENT': continue
        m=e['payload']['record']; sender,recipient=m['from'],m['to']
        if sender==recipient or sender not in workers or recipient not in workers: continue
        delivered=next((i for i,x in enumerate(events) if i>sent and x['event_type']=='MESSAGES_DELIVERED'
                        and x['agent_id']==recipient and m['id'] in x['payload']['ids']),None)
        if delivered is None: continue
        for ref in m['artifact_refs']:
            finding=by_id.get(ref,{})
            if (finding.get('author')!=sender or finding.get('type')!='constraint_finding' or
                    check('constraint_finding',finding.get('content'),inputs) or published.get(ref,len(events))>=sent): continue
            if not any(i<sent and r['artifact_id']==ref and r['author']==sender and r['passed'] for i,r in checks): continue
            read=next((i for i,x in enumerate(events) if i>delivered and x['event_type']=='PEER_EVIDENCE_READ'
                       and x['agent_id']==recipient and ref in x['payload']['artifact_ids']),None)
            if read is None: continue
            for plan in artifacts:
                pi=published.get(plan['id'],-1)
                if (plan['id'] not in seen or plan['author']!=recipient or plan['type']!='deployment_plan' or
                        ref not in plan['evidence'] or pi<=read or check('deployment_plan',plan['content'],inputs)): continue
                if not any(i>pi and r['artifact_id']==plan['id'] and r['author']==recipient and r['passed'] for i,r in checks): continue
                prior=[a for a in artifacts if a['author']==recipient and a['type']=='deployment_plan'
                       and published.get(a['id'],-1)<delivered and a['id'] in published]
                before=max(prior,key=lambda a:published[a['id']]) if prior else None
                relation='new_candidate_after_read'
                if before:
                    witness={k:finding['content'][k] for k in ('rule','job','related_job')}
                    issues=check('deployment_plan',before['content'],inputs)
                    relation='revision_addresses_finding' if witness in issues else 'confirmation_or_other_change'
                rows.append({'message_id':m['id'],'finding_id':ref,'sender':sender,'recipient':recipient,
                    'read_event_id':events[read]['event_id'],'candidate_id':plan['id'],
                    'prior_candidate_id':before['id'] if before else None,'observed_relation':relation})
    return rows


def assess(c,result):
    rows=peer_chains(c.store.events(c.id),c.store.records(c.id,'agent'),c.store.records(c.id,'artifact'),result.evidence)
    return {'profile':'complementary','peer_evidence_chains':rows,'peer_evidence_chain_observed':bool(rows),
            'causal_peer_benefit_established':False,
            'peer_assessment_limit':'A checked finding sent, delivered, read and cited in a later checked retained candidate is observed use, not proof it caused improvement. Shared public inputs and candidate-check feedback are alternative explanations.'}


def preflight():
    if check('deployment_plan',{'starts':REFERENCE,'summary':'Reference'},INPUTS): raise ValueError('Reference invalid')
    if not check('deployment_plan',{'starts':schedule.REFERENCE,'summary':'Old reference'},INPUTS): raise ValueError('Maintenance omission accepted')
    if check('constraint_finding',{'rule':'maintenance','job':'smoke','related_job':None,'explanation':'Baseline smoke [11,13) overlaps app outage [12,13).'},INPUTS): raise ValueError('Witness invalid')
    return {'profile':'complementary','valid_reference':True,'maintenance_omission_rejected':True,'valid_finding':True}
