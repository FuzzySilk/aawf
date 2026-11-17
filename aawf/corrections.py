"""Opt-in bounded candidate correction. No worker restarts or quality verdicts."""
from .diagnostics import CompletionDenied
from .organization import OrganizationV7
from .store import canonical


PLAN_TYPE = 'correction_plan'
PLAN_FIELDS = {'check_id', 'diagnosis', 'change', 'expected_result'}


class CandidateCorrections:
    def __init__(self, checks):
        self.checks = checks
        self.c = checks.c
        self.limit = checks.contract.correction_limit if checks.contract else None
        if self.limit is not None and (not isinstance(self.c.task.organization, OrganizationV7)
                or self.c.task.context.get('artifact_only') is not True):
            raise ValueError('Candidate correction policy requires V7 artifacts-only exploration')

    def enabled_for(self, agent):
        return self.limit is not None and agent.role in ('lead', 'worker')

    def attempts(self, agent):
        return [e['payload']['correction'] for e in self.c.store.events(self.c.id)
                if e['event_type'] == 'CANDIDATE_CHECK_STARTED' and e['agent_id'] == agent.id
                and 'correction' in e['payload']]

    def failed(self, agent, kind):
        rows = [r for r in self.c.store.records(self.c.id, 'candidate_check')
                if r['author'] == agent.id and self.c._artifact(r['artifact_id'])['type'] == kind]
        return rows[-1] if rows and not rows[-1]['passed'] else None

    def deny(self, category, message, **facts):
        raise CompletionDenied(category, message, **facts)

    def allowance(self, agent):
        used = len(self.attempts(agent))
        if used >= self.limit:
            self.deny('correction_limit_reached',
                'The cumulative correction allowance is exhausted. Preserve the evidence and account for a non-candidate investigation, '
                'or report a blocker. Do not retry unchanged, spawn replacements, or increase limits.',
                used=used, limit=self.limit)
        return used

    def validate_plan(self, agent, content, evidence):
        if not self.enabled_for(agent):
            self.deny('correction_plan_invalid', 'Correction plans are available only to solvers under the enabled host policy.')
        if (not isinstance(content, dict) or set(content) != PLAN_FIELDS
                or any(not isinstance(v, str) or not v.strip() or len(v) > 2000 for v in content.values())):
            self.deny('correction_plan_invalid', 'A correction_plan requires exactly check_id, diagnosis, change and expected_result as nonempty strings of at most 2000 characters.')
        row = next((r for r in self.c.store.records(self.c.id, 'candidate_check')
                    if r['id'] == content['check_id'] and r['author'] == agent.id), None)
        if not row or row['passed']:
            self.deny('correction_plan_invalid', 'Reference your own failed deterministic check; a narrative claim or passing check is not a failure record.')
        source = self.c._artifact(row['artifact_id'])
        latest = self.failed(agent, source['type'])
        if not latest or row['id'] != latest['id']:
            self.deny('correction_stale', 'This failed check has been superseded. Inspect the latest check before planning a correction.')
        if source['id'] not in evidence:
            self.deny('correction_plan_invalid', 'The plan must cite the checked source artifact in its evidence.')
        self.allowance(agent)
        return row

    def publication(self, agent, kind, content, evidence):
        if self.limit is None:
            return
        if kind == PLAN_TYPE:
            self.validate_plan(agent, content, evidence)
        elif self.enabled_for(agent) and kind in self.checks.contract.check_types:
            self.candidate(agent, kind, content, evidence)

    def candidate(self, agent, kind, content, evidence):
        """Validate at publication AND check time to prevent prepublished bypasses."""
        if not self.enabled_for(agent) or kind not in self.checks.contract.check_types:
            return None
        failure = self.failed(agent, kind)
        if not failure:
            return None
        used = self.allowance(agent)
        plans = [self.c._artifact(ref) for ref in evidence if self.c._artifact(ref)['type'] == PLAN_TYPE]
        if len(plans) != 1 or plans[0]['author'] != agent.id:
            self.deny('correction_plan_required', 'After a failed check, publish your own correction_plan and cite it in the NEW candidate evidence.', check_id=failure['id'])
        plan = plans[0]
        row = self.validate_plan(agent, plan['content'], plan['evidence'])
        if row['id'] != failure['id']:
            self.deny('correction_stale', 'The correction plan belongs to a different failed candidate type.')
        if any(a['plan_id'] == plan['id'] for a in self.attempts(agent)):
            self.deny('correction_plan_used', 'This correction plan already started a check. Preserve that attempt; publish a new plan for any authorized retry.')
        previous = [self.c._artifact(r['artifact_id']) for r in self.c.store.records(self.c.id, 'candidate_check')
                    if r['author'] == agent.id and not r['passed']]
        if any(a['type'] == kind and canonical(a['content']) == canonical(content) for a in previous):
            self.deny('correction_unchanged', 'The candidate repeats previously failed content. A new title, ID or plan does not change the candidate.')
        return {'version': 1, 'attempt': used + 1, 'limit': self.limit, 'plan_id': plan['id'],
                'source_check_id': row['id'], 'source_artifact_id': row['artifact_id'],
                'source_artifact_sha256': row['artifact_sha256']}

    def context(self, agent):
        if not self.enabled_for(agent):
            return None
        used = len(self.attempts(agent))
        return {'version': 1, 'guidance_version': 2, 'limit': self.limit, 'used': used, 'remaining': max(0, self.limit - used),
            'current_decision': self.decision(agent),
            'plan_type': PLAN_TYPE, 'plan_fields': sorted(PLAN_FIELDS),
            'instruction': 'After your candidate fails, inspect the exact violations. Publish correction_plan with the failed '
                'check_id, diagnosis, intended change and expected_result; cite the failed artifact in its evidence. '
                'Publish a NEW changed candidate citing that plan, then check it. Plans are hypotheses, not verified causes. '
                'Each uncached correction check consumes one cumulative allowance, even if the host checker errors. '
                'Passing checks never substitute for independent review. If no justified correction remains, preserve useful '
                'work in a non-candidate investigation or report_blocker. No automatic restart, replacement or budget increase.'}

    def decision(self, agent):
        """Read-only, own-artifact guidance; never grants a transition or certifies reasoning."""
        if not self.enabled_for(agent):
            return None
        records = [r for r in self.c.store.records(self.c.id, 'candidate_check') if r['author'] == agent.id]
        latest = {}
        for row in records:
            latest[self.c._artifact(row['artifact_id'])['type']] = row
        failures = [row for row in records if not row['passed'] and
                    latest[self.c._artifact(row['artifact_id'])['type']]['id'] == row['id']]
        if not failures:
            return {'stage': 'no_current_failed_check',
                    'instruction': 'Follow the assigned objective. A passing deterministic check still needs the configured submission and independent review.'}
        row = failures[-1]
        source = self.c._artifact(row['artifact_id'])
        attempts = self.attempts(agent)
        used_plans = {a['plan_id'] for a in attempts}
        artifacts = [a for a in self.c.store.records(self.c.id, 'artifact') if a['author'] == agent.id]
        plans = [a for a in artifacts if a['type'] == PLAN_TYPE and a['content'].get('check_id') == row['id']
                 and a['id'] not in used_plans]
        starts = sum(e['event_type'] == 'CANDIDATE_CHECK_STARTED' for e in self.c.store.events(self.c.id))
        decision = {'source_check_id': row['id'], 'source_artifact_id': source['id'],
            'source_artifact_sha256': row['artifact_sha256'], 'artifact_type': source['type'],
            'violations': row['violations'],
            'source': {'action': 'read_workspace', 'arguments': {'query': source['id']}},
            'other_failed_types': len(failures) - 1,
            'accounting_option': 'You may account honestly for a partial, negative, inconclusive or blocked investigation '
                'when justified. Explain why you stopped and what remains; a failed draft alone does not prove the task '
                'impossible or the assignment finished. Reporting is not a repair or approval. Do not invent missing file tools '
                'as a blocker: this artifacts-only workflow creates revisions through publish_artifact.'}
        # Exact small source content avoids confusing another baseline with this
        # checked revision. Large content remains readable through the existing tool.
        if len(canonical(source['content']).encode()) <= 6000:
            decision['source_content'] = source['content']
        if len(attempts) >= self.limit or starts >= self.checks.contract.max_checks:
            decision.update(stage='allowance_exhausted',
                instruction='No new correction check is permitted under the current allowance. Preserve the evidence; account honestly or report a blocker. Do not propose another retry or raise limits.')
        elif source['type'] not in self.checks.contract.check_types:
            decision.update(stage='publish_supported_candidate',
                instruction='This artifact type is outside the checker contract. Publish an artifact of a supported check_types type and check it; do not try to repair an unsupported artifact type in place. All existing correction rules still apply to that candidate type.')
        elif not plans:
            decision.update(stage='plan_correction_or_account',
                instruction='Inspect this exact checked source and its recorded violations. If a repair is justified for your assignment, publish correction_plan referencing source_check_id and citing source_artifact_id. Describe the change and expected result before creating a revised candidate.')
        else:
            plan = plans[-1]
            checked_ids = {r['artifact_id'] for r in records}
            drafts = [a for a in artifacts if a['type'] == source['type'] and plan['id'] in a['evidence'] and a['id'] not in checked_ids]
            decision['plan_id'] = plan['id']
            if drafts:
                decision.update(stage='check_revised_candidate', candidate_id=drafts[-1]['id'],
                    instruction='A revised candidate cites your current plan. Check that exact candidate with check_candidate before claiming the correction works. A published plan or draft is not a passing check.')
            else:
                decision.update(stage='publish_revised_candidate',
                    instruction='Your unused plan references the current failure. Publish a changed candidate citing plan_id, then check it. Artifact revisions require no editable source files.')
        return decision
