"""V6 investigation accounting. Recording an outcome never certifies its claims."""
import hashlib

from .diagnostics import CompletionDenied
from .organization import OrganizationV6
from .store import canonical


REPORT_TYPE = 'investigation_report'
OUTCOMES = ('candidate', 'partial', 'negative', 'inconclusive', 'blocked')
FIELDS = {'outcome', 'work_performed', 'findings', 'limitations', 'next_steps'}


class InvestigationOutcomes:
    def __init__(self, controller):
        self.c = controller
        self.enabled = isinstance(controller.task.organization, OrganizationV6)

    def context(self):
        return {'version': 1, 'report_type': REPORT_TYPE, 'outcomes': list(OUTCOMES),
                'content_fields': {'outcome': 'one of outcomes',
                    'work_performed': 'nonempty text, at most 4000 characters',
                    'findings': '1..20 nonempty strings, at most 2000 characters each',
                    'limitations': '0..20 nonempty strings; required for non-candidate outcomes',
                    'next_steps': '0..20 nonempty strings; required for non-candidate outcomes'},
                'instruction': 'Publish investigation_report with exactly these content fields and evidence artifact IDs. '
                    'Candidate, partial and negative reports require your own evidence. Candidate reports must cite your own '
                    'deliverable and pass configured candidate checks. Negative findings disprove only the stated approach, '
                    'not all solutions. Submit exactly one report plus any own result artifacts using complete_agent. '
                    'Put remaining research uncertainties in limitations, not unresolved completion obligations. '
                    'unresolved must be empty to account for the investigation. A blocked report records an execution '
                    'obstacle; report_blocker instead leaves an unfinished worker resumable. Accounting is not truth, '
                    'solution acceptance, or permission to drop objective requirements. The lead must inspect all reports '
                    'and independently verify a separate final deliverable. No replacement workers or automatic retries.'}

    def validate_report(self, agent, content, evidence):
        def deny(message):
            raise CompletionDenied('investigation_report_invalid', message)
        if agent.role != 'worker':
            deny('Only an assigned exploration worker can publish an investigation report; the lead submits a separate final deliverable.')
        if not isinstance(content, dict) or set(content) != FIELDS:
            deny('Investigation report content requires exactly: ' + ', '.join(sorted(FIELDS)))
        if not isinstance(content['outcome'], str) or content['outcome'] not in OUTCOMES:
            deny('Unknown investigation outcome; use candidate, partial, negative, inconclusive or blocked.')
        work = content['work_performed']
        if not isinstance(work, str) or not work.strip() or len(work) > 4000:
            deny('work_performed must describe the actual investigation in 1..4000 characters.')
        for key in ('findings', 'limitations', 'next_steps'):
            values = content[key]
            if (not isinstance(values, list) or len(values) > 20 or
                    any(not isinstance(v, str) or not v.strip() or len(v) > 2000 for v in values)):
                deny(key + ' must contain at most 20 nonempty strings of at most 2000 characters.')
        if not content['findings']:
            deny('Record at least one finding, including an explicit statement of uncertainty when inconclusive.')
        if content['outcome'] != 'candidate' and (not content['limitations'] or not content['next_steps']):
            deny('Non-candidate outcomes require limitations and next_steps; a stopped approach does not close the overall objective.')
        records = [self.c._artifact(ref) for ref in evidence]
        for record in records:
            self.c.communication.require_artifact(agent, record)
        if content['outcome'] in ('candidate', 'partial', 'negative') and not any(
                r['author'] == agent.id and r['type'] != REPORT_TYPE for r in records):
            deny('Candidate, partial and negative reports require at least one own evidence artifact; narrative alone is not a supported contribution.')

    def submission(self, agent, artifact_ids):
        if len(artifact_ids) != len(set(artifact_ids)):
            raise CompletionDenied('investigation_report_invalid', 'Submit each artifact ID only once; duplicate references do not add evidence.')
        reports = [self.c._artifact(ref) for ref in artifact_ids if self.c._artifact(ref)['type'] == REPORT_TYPE]
        if len(reports) != 1:
            raise CompletionDenied('investigation_report_required',
                'Submit exactly one of your investigation_report artifacts to account for this attempt. A report is not final solution approval.',
                report_count=len(reports))
        report = reports[0]
        self.validate_report(agent, report['content'], report['evidence'])
        return report

    def check_candidates(self, agent, report, artifact_ids):
        # A non-candidate outcome may retain a failed draft as evidence without
        # relabeling that draft as an accepted candidate or final deliverable.
        if report['content']['outcome'] != 'candidate':
            return
        contract = self.c.candidate_checks.contract
        def is_candidate(ref):
            artifact = self.c._artifact(ref)
            return (artifact['author'] == agent.id and artifact['type'] != REPORT_TYPE
                    and (not contract or artifact['type'] == contract.deliverable_type))
        if not any(is_candidate(ref) for ref in report['evidence']):
            raise CompletionDenied('candidate_missing', 'A candidate outcome requires your own deliverable artifact; use an honest non-candidate outcome for unfinished work.')
        # Additional submitted deliverables cannot hide behind a valid report.
        candidates = [ref for ref in dict.fromkeys([*report['evidence'], *artifact_ids]) if is_candidate(ref)]
        self.c.candidate_checks.require(agent, candidates)

    @staticmethod
    def metadata(report):
        return {'outcome_version': 1, 'outcome': report['content']['outcome'],
                'report_id': report['id'],
                'report_sha256': hashlib.sha256(canonical(report).encode()).hexdigest(),
                'investigation_accounted': True, 'solution_accepted': False}

    def restore_check(self):
        if not self.enabled:
            return
        attempts = self.c.exploration.attempts()
        seen = set()
        for attempt in attempts:
            agent = self.c.agents.get(attempt['agent_id'])
            if not agent or agent.role != 'worker' or agent.status != 'completed' or agent.id in seen:
                raise ValueError('Saved investigation attempt has inconsistent worker state')
            seen.add(agent.id)
            try:
                refs = attempt['artifacts']
                if not refs or len(refs) != len(set(refs)) or any(self.c._artifact(r)['author'] != agent.id for r in refs):
                    raise ValueError('Invalid investigation ownership')
                report = self.submission(agent, refs)
                if any(attempt.get(k) != v for k, v in self.metadata(report).items()):
                    raise ValueError('Invalid investigation outcome metadata')
            except (KeyError, TypeError, CompletionDenied) as exc:
                raise ValueError('Saved investigation report is inconsistent') from exc
        if any(a.role == 'worker' and a.status == 'completed' and a.id not in seen for a in self.c.agents.values()):
            raise ValueError('Completed worker is missing its accounted investigation')
