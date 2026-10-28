"""Completion-time checks owned by the host, separate from model verification."""
import asyncio
import copy
from uuid import uuid4

from .acceptance_profiles import PROFILES, validate
from .dependencies import validate_environment
from .sandbox import DockerPython, source_snapshot
from .store import identifier


class HostAcceptance:
    def __init__(self, program):
        self.program = program
        self.c = program.controller
        self.contract = copy.deepcopy(validate(self.c.task.context.get('host_acceptance')))
        self.runner = None
        self.lock = asyncio.Lock()
        if self.contract:
            if not self.c.task.context.get('python_sandbox'):
                raise ValueError('Host acceptance checks require Python build mode')
            self.environment = copy.deepcopy(validate_environment(self.c.task.context.get('execution_environment')))
            self.runner = DockerPython(program.workspace, self.environment['image_id'], self.environment)

    def key(self):
        # Revalidate rather than trusting mutable context or silently adopting new checks.
        if validate(self.c.task.context.get('host_acceptance')) != self.contract:
            raise ValueError('Host acceptance contract changed')
        if self.c.task.context.get('execution_environment') != self.environment:
            raise ValueError('Host acceptance environment changed')
        return {'contract': self.contract, 'source_snapshot_sha256': source_snapshot(self.program.workspace.root)[2],
                'execution_environment': self.environment}

    def latest(self, key):
        return next((r for r in reversed(self.c.store.records(self.c.id, 'host_acceptance'))
                     if all(r.get(k) == v for k, v in key.items())), None)

    def context(self):
        if not self.contract:
            return {'status': 'not_configured'}
        key = self.key()
        record = self.latest(key)
        return {**key, 'status': record['status'] if record else 'pending',
                'record_id': record['id'] if record else None,
                'diagnostic': record.get('diagnostic', '') if record else '',
                'description': PROFILES[self.contract['profile']]['description'],
                'instruction': 'Final completion runs these host-owned checks in the sandbox. '
                    'A failed check blocks completion despite model approval. Fix the reported behavior, '
                    'add regression coverage, rerun tests and obtain review of the new source. '
                    'No extra execution occurs when a finished result for identical source/checks/environment is reused.'}

    def save(self, key, status, **values):
        return self.c.store.put(self.c.id, 'host_acceptance',
            {'id': identifier('acceptance'), **key, 'status': status, **values}, 'HOST_ACCEPTANCE_RECORDED')

    async def evaluate(self):
        if not self.contract:
            return True
        async with self.lock:
            key = self.key()
            old = self.latest(key)
            if old and old['status'] in ('passed', 'failed'):
                return True if old['status'] == 'passed' else 'Configured host acceptance failed: ' + old['diagnostic']
            # Counts against the same run's tool budget; no model/API request is made.
            self.c.ledger.count_tool()
            self.save(key, 'running')
            marker = 'AAWF_HOST_ACCEPTANCE_' + uuid4().hex
            code = PROFILES[self.contract['profile']]['code'] + '\nprint(' + repr(marker) + ')\n'
            try:
                result = await self.runner.run_check(code, timeout_seconds=30)
                bound = (result.get('snapshot_sha256') == key['source_snapshot_sha256']
                         and result.get('execution_environment') == key['execution_environment']
                         and self.key() == key)
                passed = bound and result.get('success') is True and marker in result.get('stdout', '').splitlines()
                status = 'passed' if passed else 'failed' if bound else 'unavailable'
                diagnostic = ('All configured executable checks passed.' if passed else
                              (result.get('stderr', '')[-2400:] or 'Checks did not reach their completion marker.') if bound
                              else 'Source or Python environment changed during acceptance; result cannot be used.')
                self.save(key, status, diagnostic=diagnostic, result=result)
                return True if passed else 'Configured host acceptance ' + status + ': ' + diagnostic
            except asyncio.CancelledError:
                self.save(key, 'interrupted', diagnostic='Host check interrupted; no pass recorded.')
                raise
            except (OSError, ValueError, RuntimeError) as exc:
                self.save(key, 'unavailable', diagnostic='Sandbox acceptance unavailable (' + type(exc).__name__ + '); no pass recorded.')
                return 'Host acceptance unavailable; restore the sandbox before completing.'
