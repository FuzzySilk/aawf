"""A constrained investigation can fail while the overall release remains feasible."""
import hashlib
from dataclasses import replace
from pathlib import Path

from examples import swarm_schedule as schedule


INPUTS = {'jobs': schedule.JOBS, 'baseline_starts': {**schedule.REFERENCE, 'smoke': 11},
          'deadline': 15, 'hypothesis': {'job': 'smoke', 'fixed_start': 11}}


def check(kind, content, inputs):
    if kind == 'deployment_plan':
        if (not isinstance(content, dict) or set(content) != {'starts', 'summary'} or
                not isinstance(content['summary'], str) or not content['summary'].strip()):
            return [{'rule': 'plan_shape'}]
        return schedule.violations(content['starts'], inputs['jobs'], inputs['deadline'])
    fields = {'job', 'path', 'earliest_start', 'summary'}
    if (kind not in ('hypothesis_refutation', 'dependency_bound') or not isinstance(content, dict)
            or set(content) != fields or not isinstance(content['summary'], str) or not content['summary'].strip()):
        return [{'rule': 'bound_shape'}]
    path, job, earliest = content['path'], content['job'], content['earliest_start']
    jobs = inputs['jobs']
    if (not isinstance(job, str) or job not in jobs or not isinstance(path, list) or not path
            or any(not isinstance(p, str) or p not in jobs for p in path)
            or len(set(path)) != len(path) or job in path or type(earliest) is not int):
        return [{'rule': 'bound_path_shape'}]
    chain = [*path, job]
    if any(a not in jobs[b]['after'] for a, b in zip(chain, chain[1:])):
        return [{'rule': 'bound_dependency_edge'}]
    if earliest != sum(jobs[p]['duration'] for p in path):
        return [{'rule': 'bound_arithmetic'}]
    hypothesis = inputs['hypothesis']
    if kind == 'hypothesis_refutation' and (job != hypothesis['job'] or earliest <= hypothesis['fixed_start']):
        return [{'rule': 'does_not_refute_hypothesis'}]
    return []


def contract(base):
    digest = hashlib.sha256(Path(__file__).read_bytes() + Path(schedule.__file__).read_bytes()).hexdigest()
    return replace(base, name='failed_approach_release', version=1, inputs=INPUTS,
        check_types=('deployment_plan', 'hypothesis_refutation', 'dependency_bound'),
        checker=check, implementation_sha256=digest,
        description='Check release schedules or dependency-path lower bounds. A refutation applies only to '
                    'the fixed-start hypothesis, never global infeasibility. Prose still needs independent review.')


def task(base, candidate_contract):
    return replace(base, context={**base.context, 'release_case': INPUTS,
                                  'candidate_contract': candidate_contract.descriptor()},
        organization=replace(base.organization, approaches=(
            'Investigate whether retaining smoke at minute 11 is feasible; prove or refute only that restriction.',
            'Independently derive useful dependency lower bounds and legal interval boundaries for lead synthesis.')),
        objective='''Investigate and repair the fictional release in task.context.release_case. All roles use the selected model. These are declared bounded investigations, not scripted findings or private inputs.
Worker 1: investigate the hypothesis that smoke can stay at its baseline start while satisfying all dependencies. If impossible, derive a concrete dependency-path lower bound; publish hypothesis_refutation and check it. Do not claim the overall release is impossible. If your evidence does not refute it, report that honestly. You are investigating a restricted approach, not required to solve the entire schedule.
Worker 2: independently derive useful dependency lower bounds and interval observations for synthesis. Publish and check dependency_bound where useful. You need not supply a complete plan. A full checked candidate is allowed if you discover one; do not hide a solution to force recovery.
Both bound artifact types require exactly {"job":"target job ID","path":["ordered predecessor IDs, excluding target"],"earliest_start":integer,"summary":"arithmetic and limits"}. Every consecutive edge, including the last path element to job, must be a dependency. earliest_start is the sum of path durations: a lower bound from nonnegative starts, not necessarily an achievable time. A hypothesis_refutation must establish a bound above the hypothesized fixed start for that job. Derive values from public inputs; no answer is supplied by the host.
Both workers: use ordinary publication and check_candidate. Choose a truthful candidate, partial, negative, inconclusive or blocked outcome in exactly one investigation_report. Cite your actual artifacts, account for limits, and complete. A negative outcome means your investigated restriction failed, not the whole task. You may share concrete findings with active peers; do not wait for agreement, poll or fabricate failure. Candidate reports require an own checked deployment_plan.
Lead: inspect both actual investigations. Preserve both reports and all submitted contributions, explaining which claims you use or reject. If useful evidence exists but no complete checked solution, choose_recovery with a bounded lead_followup to construct and check a schedule; submit_candidate then finish_followup with actual findings or honest limits. Inspect sources before opening the four-action follow-up. If workers already solved the task, reuse_evidence is allowed: report that no recovery was demonstrated. Do not manufacture extra work. Submit a separate final deployment_plan retaining any closed recovery result and worker evidence. Obtain independent review of that exact final artifact and complete only after acceptance. Never restart workers or increase limits.
Rules: all seven non-preemptive jobs have nonnegative integer starts, every predecessor must finish before its dependent starts, and jobs sharing a resource cannot overlap. Intervals are [start,finish); touching endpoints are allowed. All jobs finish by minute 15. Durations, dependencies, resources and baseline are in release_case. The fixed-start hypothesis constrains Worker 1's investigation ONLY; it is not a final-plan requirement. deployment_plan has exactly {"starts":{"each job ID":integer},"summary":"actual changes, evidence use and limits"}. This is planning inspection, not an executed release.
Verifier: independently recalculate the final schedule and cited dependency arithmetic. Check that rejection of a restricted hypothesis was not confused with global impossibility. Inspect the actual evidence and provide criterion-by-criterion review; prior checks and outcome labels are not proof. Disclose limits.''')


def preflight():
    witness = {'job': 'smoke', 'path': ['backup', 'schema', 'copy', 'index'],
               'earliest_start': 12, 'summary': 'Local oracle fixture; not worker reasoning.'}
    assert not check('hypothesis_refutation', witness, INPUTS)
    assert check('hypothesis_refutation', {**witness, 'earliest_start': 11}, INPUTS)
    assert not check('deployment_plan', {'starts': schedule.REFERENCE, 'summary': 'Oracle'}, INPUTS)
    assert check('deployment_plan', {'starts': INPUTS['baseline_starts'], 'summary': 'Seed'}, INPUTS)
    return {'profile': 'failed-approach', 'restricted_hypothesis_refutable': True,
            'overall_task_feasible': True, 'forced_worker_outcomes': False, 'api_calls': 0}


def recovery_chains(events, artifacts, attempts, final_ids, lead_id, inputs=INPUTS):
    """Conservative recorded chain, not a semantic or causal-benefit verdict."""
    by_id = {a['id']: a for a in artifacts}
    published = {e['payload']['record']['id']: i for i, e in enumerate(events)
                 if e['event_type'] == 'ARTIFACT_CREATED'}
    checks = [(i, e['payload']['record']) for i, e in enumerate(events)
              if e['event_type'] == 'CANDIDATE_CHECK_COMPLETED']

    def closure(refs):
        seen, pending = set(), list(refs)
        while pending:
            ref = pending.pop()
            if ref not in seen:
                seen.add(ref); pending.extend(by_id.get(ref, {}).get('evidence', []))
        return seen

    def checked(artifact, before):
        return any(published.get(artifact['id'], len(events)) < i < before and r['passed']
                   and r['artifact_id'] == artifact['id'] and r['author'] == artifact['author']
                   for i, r in checks)

    retained = closure(final_ids); rows = []
    for attempt in attempts:
        if not attempt.get('investigation_accounted') or attempt['outcome'] != 'negative': continue
        report_id = attempt['report_id']; report_pos = published.get(report_id, -1)
        for ref in closure([report_id]) & retained:
            source = by_id.get(ref, {})
            if (source.get('type') != 'hypothesis_refutation' or source.get('author') != attempt['agent_id']
                    or check('hypothesis_refutation', source.get('content'), inputs) or not checked(source, report_pos)): continue
            for decision in artifacts:
                if (decision['type'] != 'recovery_decision' or decision['author'] != lead_id
                        or decision['content']['choice'] != 'lead_followup'
                        or decision['content']['worker_id'] != attempt['agent_id']
                        or report_id not in closure(decision['evidence'])): continue
                start = published.get(decision['id'], -1)
                if start <= report_pos: continue
                for result in artifacts:
                    if (result['id'] not in retained or result['type'] != 'recovery_result'
                            or result['author'] != lead_id or result['content']['outcome'] != 'findings'
                            or result['content']['decision_id'] != decision['id']
                            or decision['id'] not in result['evidence']): continue
                    end = published.get(result['id'], -1)
                    actions = [e for i, e in enumerate(events) if start < i < end
                               and e['event_type'] == 'RECOVERY_ACTION_STARTED'
                               and e['agent_id'] == lead_id and e['payload']['decision_id'] == decision['id']]
                    if not 0 < len(actions) <= decision['content']['max_actions'] <= 4: continue
                    for candidate_id in result['evidence']:
                        candidate = by_id.get(candidate_id, {})
                        if (candidate.get('type') != 'deployment_plan' or candidate.get('author') != lead_id
                                or not start < published.get(candidate_id, -1) < end
                                or check('deployment_plan', candidate.get('content'), inputs)
                                or candidate['content']['starts'] == inputs['baseline_starts']
                                or not checked(candidate, end)): continue
                        if not any(f != candidate_id and published.get(f, -1) > end
                                   and result['id'] in closure([f]) for f in final_ids): continue
                        rows.append({'worker_id': attempt['agent_id'], 'report_id': report_id,
                                     'refutation_id': ref, 'decision_id': decision['id'],
                                     'candidate_id': candidate_id, 'result_id': result['id'],
                                     'followup_actions': len(actions)})
    return rows


def assess(c, result, live_provider=False):
    finals = list(result.evidence) if result.status == 'completed' else []
    rows = recovery_chains(c.store.events(c.id), c.store.records(c.id, 'artifact'),
                           c.exploration.attempts(), finals, c.root_id)
    from examples.live_worker_recovery import accept
    accepted = result.status == 'completed' and result.verified and accept(c, [c._artifact(r) for r in finals]) is True
    return {'profile': 'failed-approach', 'recovery_chains': rows,
            'accepted_recovery_chain': bool(rows) and accepted,
            'live_worker_recovery_observed': bool(rows) and accepted and live_provider,
            'causal_recovery_benefit_established': False,
            'recovery_limitations': 'A declared restricted investigation, not spontaneous failure or broad reliability. '
                'A valid result without this chain is successful completion but not demonstrated recovery. '
                'Structured checks do not certify all prose; manual semantic assessment remains required.'}
