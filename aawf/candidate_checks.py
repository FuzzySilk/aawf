"""Opt-in, host-owned checks of immutable artifacts; never independent approval."""
import copy
import hashlib
import re
from dataclasses import dataclass
from typing import Callable

from .store import canonical, identifier
from .tools import PolicyDenied
from .diagnostics import CompletionDenied


@dataclass(frozen=True)
class CandidateContract:
    name: str
    version: int
    deliverable_type: str
    check_types: tuple[str, ...]
    description: str
    implementation_sha256: str
    inputs: dict
    checker: Callable
    worker_submission_required: bool = False
    max_checks: int = 100
    completed_attempts_required: bool = False
    correction_limit: int | None = None

    def descriptor(self):
        if (not isinstance(self.name, str) or not re.fullmatch(r'[a-z][a-z0-9_]{0,79}', self.name)
                or type(self.version) is not int or self.version < 1
                or not isinstance(self.deliverable_type, str) or not self.deliverable_type
                or not isinstance(self.check_types, tuple) or not self.check_types
                or any(not isinstance(t, str) or not t for t in self.check_types)
                or self.deliverable_type not in self.check_types
                or not isinstance(self.description, str) or not 0 < len(self.description) <= 4000
                or not isinstance(self.implementation_sha256, str) or not re.fullmatch(r'[a-f0-9]{64}', self.implementation_sha256)
                or type(self.worker_submission_required) is not bool
                or type(self.completed_attempts_required) is not bool
                or type(self.max_checks) is not int or not 1 <= self.max_checks <= 1000
                or (self.correction_limit is not None and (type(self.correction_limit) is not int or not 1 <= self.correction_limit <= 10))
                or (self.correction_limit is not None and 'correction_plan' in self.check_types)
                or not isinstance(self.inputs, dict) or len(canonical(self.inputs).encode()) > 64000
                or not callable(self.checker)):
            raise ValueError('Invalid host candidate contract')
        descriptor = {'name': self.name, 'version': self.version, 'deliverable_type': self.deliverable_type,
                'check_types': list(self.check_types), 'description': self.description,
                'implementation_sha256': self.implementation_sha256,
                'inputs_sha256': hashlib.sha256(canonical(self.inputs).encode()).hexdigest(),
                'worker_submission_required': self.worker_submission_required, 'max_checks': self.max_checks}
        # Preserve existing descriptor hashes for contracts that predate this option.
        if self.completed_attempts_required:
            descriptor['completed_attempts_required'] = True
        if self.correction_limit is not None:
            descriptor['correction_policy'] = {'version': 1, 'max_attempts_per_solver': self.correction_limit}
        return descriptor


class CandidateChecks:
    def __init__(self, controller, contract=None):
        self.c = controller
        self.contract = copy.deepcopy(contract)
        if self.contract and self.contract.completed_attempts_required and not self.c.exploration.config:
            raise ValueError('Completed-attempt readiness requires a host exploration population')
        saved = self.c.task.context.get('candidate_contract')
        descriptor = self.contract.descriptor() if self.contract else None
        if saved is not None and saved != descriptor:
            raise ValueError('Saved candidate checks require the original host contract and checker; generic continuation cannot omit or replace them')
        if descriptor:
            self.c.task.context['candidate_contract'] = copy.deepcopy(descriptor)
        self.descriptor = descriptor
        self.digest = hashlib.sha256(canonical(descriptor).encode()).hexdigest() if descriptor else None
        from .corrections import CandidateCorrections
        self.corrections = CandidateCorrections(self)

    def context(self, agent):
        if not self.contract:
            return None
        own_checks = [r for r in self.c.store.records(self.c.id, 'candidate_check') if r['author'] == agent.id]
        recent = []
        for row in own_checks[-5:]:
            if agent.role == 'verifier' and row['artifact_id'] != agent.verification_target:
                continue
            # Older check records stored the requester in author. The immutable
            # artifact supplies its producer without rewriting the audit trail.
            if 'candidate_author_id' not in row:
                row = {**row, 'candidate_author_id': self.c._artifact(row['artifact_id'])['author'],
                       'requested_by': agent.id}
            recent.append(row)
        context = {'contract': self.descriptor, 'recent_checks': recent,
                'instruction': 'Publish your candidate, then check_candidate(artifact_id) to inspect deterministic violations. '
                    'Correct failures in a NEW artifact. Checks are not independent verification, do not prove semantic quality '
                    'or peer influence, and do not complete the task. Review requests and final submission enforce this contract. '
                    'Use only your own artifacts; a verifier can check its assigned candidate independently.'}
        if agent.role == 'verifier':
            context['instruction'] = ('Check your assigned artifact. Its candidate_author_id identifies the producer. '
                'You are the requester of an independent recomputation of the host check. Inspect the evidence '
                'and issue your own review verdict. Only a solver can publish a replacement candidate.')
        recovery = self.corrections.context(agent)
        if recovery is not None:
            context['correction_policy'] = recovery
        return context

    def check(self, agent, artifact_id):
        if not self.contract:
            raise PolicyDenied('Candidate checks are not enabled by this host')
        artifact = self.c._artifact(artifact_id)
        allowed = artifact['author'] == agent.id if agent.role != 'verifier' else artifact_id == agent.verification_target
        if not allowed:
            raise PolicyDenied('Candidate checks are limited to your own artifacts or your assigned verification target')
        self.c.communication.require_artifact(agent, artifact)
        artifact_hash = hashlib.sha256(canonical(artifact).encode()).hexdigest()
        for row in self.c.store.records(self.c.id, 'candidate_check'):
            if (row['author'], row['artifact_id'], row['artifact_sha256'], row['contract_sha256']) == (agent.id, artifact_id, artifact_hash, self.digest):
                return {**row, 'requested_by': agent.id, 'candidate_author_id': artifact['author'], 'cached': True}
        count = sum(e['event_type'] == 'CANDIDATE_CHECK_STARTED' for e in self.c.store.events(self.c.id))
        if count >= self.contract.max_checks:
            raise PolicyDenied('Cumulative candidate-check limit reached; prior matching results remain reusable')
        correction = self.corrections.candidate(agent, artifact['type'], artifact['content'], artifact['evidence'])
        metadata = {'correction': correction} if correction else {}
        self.c.emit('CANDIDATE_CHECK_STARTED', {'artifact_id': artifact_id, 'contract_sha256': self.digest, **metadata}, agent)
        try:
            issues = ([{'rule': 'artifact_type', 'allowed': list(self.contract.check_types)}]
                      if artifact['type'] not in self.contract.check_types else
                      self.contract.checker(artifact['type'], copy.deepcopy(artifact['content']), copy.deepcopy(self.contract.inputs)))
            if (not isinstance(issues, list) or len(issues) > 100
                    or any(not isinstance(issue, dict) or not isinstance(issue.get('rule'), str) for issue in issues)
                    or len(canonical(issues).encode()) > 16000):
                raise ValueError('Invalid checker result')
        except Exception:
            self.c.emit('CANDIDATE_CHECK_FAILED', {'artifact_id': artifact_id, 'reason': 'Host checker failed'}, agent)
            raise PolicyDenied('Host candidate checker failed; no passing result or review permission was recorded') from None
        record = {'id': identifier('check'), 'author': agent.id, 'artifact_id': artifact_id,
                  'requested_by': agent.id, 'candidate_author_id': artifact['author'],
                  'artifact_sha256': artifact_hash, 'contract_sha256': self.digest,
                  'passed': not issues, 'violations': issues, 'independent_verification': False, **metadata}
        return self.c.store.put(self.c.id, 'candidate_check', record, 'CANDIDATE_CHECK_COMPLETED', agent.id)

    def require(self, agent, artifact_ids):
        if not self.contract:
            return
        if not artifact_ids:
            raise CompletionDenied('candidate_missing', 'Publish a candidate before submission')
        for ref in artifact_ids:
            artifact = self.c._artifact(ref)
            if artifact['author'] != agent.id or artifact['type'] != self.contract.deliverable_type:
                raise CompletionDenied('candidate_wrong_type_or_owner', 'Submit your own ' + self.contract.deliverable_type + ' candidate; findings and peer artifacts belong in its evidence, not as final deliverables',
                                       artifact_ids=[ref], expected_type=self.contract.deliverable_type)
            result = self.check(agent, ref)
            if not result['passed']:
                guidance = ('Publish a correction_plan referencing this check and failed artifact, then publish a changed NEW '
                            'candidate citing that plan within the remaining correction allowance.'
                            if self.corrections.enabled_for(agent) else
                            'Publish a corrected NEW candidate and check it before requesting review.')
                if self.corrections.enabled_for(agent):
                    guidance = self.corrections.decision(agent)['instruction']
                error = CompletionDenied('candidate_checks_failed',
                    'Candidate failed deterministic checks. Inspect the recorded check. ' + guidance,
                    artifact_ids=[ref], check_id=result['id'], artifact_sha256=result['artifact_sha256'],
                    violation_count=len(result['violations']))
                # Preserve actionable check feedback; diagnostics retain references
                # and counts rather than copying arbitrary task or model prose.
                error.args = ('Candidate is not ready: ' + canonical({'artifact_id': ref, 'violations': result['violations']})
                              + '. ' + guidance,)
                raise error
        if agent.id == self.c.root_id and self.contract.completed_attempts_required:
            self.c.exploration.require_review_ready(agent, artifact_ids)
