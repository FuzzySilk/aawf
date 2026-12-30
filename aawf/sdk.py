"""Synchronous Python SDK for a running AAWF v1 loopback host."""
from dataclasses import dataclass, field
import json
import math
from pathlib import Path
import re
import time
from typing import Any, Literal
from uuid import uuid4

from .local_client import LocalAPIError, LocalClient


Outcome = Literal['completed', 'blocked', 'paused', 'failed', 'cancelled', 'partial']


class UnsettledRun(RuntimeError):
    """The host has no audited outcome available for this run."""

    def __init__(self, run_id, status):
        self.run_id = run_id
        self.status = status
        super().__init__(f'Run {run_id} has no settled result (state {status})')


def _save(path, data):
    path = Path(path)
    with path.open('xb') as output:
        output.write(data)
    return path


def _json(record):
    return (json.dumps(record, indent=2, ensure_ascii=False) + '\n').encode('utf-8')


def _key(key):
    return uuid4().hex if key is None else key


@dataclass(frozen=True)
class RunResult:
    """A settled response, including incomplete outcomes and their usage."""
    run_id: str
    task_id: str
    status: Outcome
    verified: bool
    summary: str
    artifacts: tuple[dict[str, Any], ...]
    open_questions: tuple[str, ...]
    agents_used: int
    elapsed_seconds: float
    usage: dict[str, Any]
    reviews: tuple[dict[str, Any], ...]
    host_acceptance: tuple[dict[str, Any], ...]
    evidence: tuple[str, ...]
    result_event_id: str

    @classmethod
    def _read(cls, run_id, data):
        if data['version'] != 1 or data['run_id'] != run_id:
            raise ValueError('Unexpected result identity or API version')
        output = data['output']
        return cls(run_id, data['task_id'], data['status'], data['verified'],
                   output['summary'], tuple(output['artifacts']), tuple(data['open_questions']),
                   data['agents_used'], data['elapsed_seconds'], data['usage'],
                   tuple(data['reviews']), tuple(data['host_acceptance']),
                   tuple(data['evidence']), data['result_event_id'])

    @property
    def cost(self) -> float:
        return self.usage['external_cost']

    def export_artifacts(self, directory: str | Path) -> tuple[Path, ...]:
        """Save this exact result's artifact records, including drafts on incomplete runs."""
        folder = Path(directory)
        folder.mkdir(parents=True, exist_ok=False)
        return tuple(_save(folder / f'artifact-{i:03}.json', _json(item))
                     for i, item in enumerate(self.artifacts, 1))


@dataclass(frozen=True)
class RunHandle:
    run_id: str
    _client: LocalClient = field(repr=False, compare=False)
    request_id: str | None = None

    def status(self) -> dict[str, Any]:
        return self._client.status(self.run_id)

    def result(self) -> RunResult:
        try:
            data = self._client.result(self.run_id)
        except LocalAPIError as exc:
            if exc.status != 409:
                raise
            raise UnsettledRun(self.run_id, self.status()['status']) from exc
        return RunResult._read(self.run_id, data)

    def wait(self, timeout: float = 300, *, poll: float = 0.5) -> RunResult:
        """Poll for a settled outcome. A polling timeout leaves the host run alone."""
        if not math.isfinite(timeout) or timeout < 0 or not math.isfinite(poll) or poll <= 0:
            raise ValueError('Use a finite nonnegative timeout and positive polling interval')
        deadline = time.monotonic() + timeout
        while True:
            state = self.status()['status']
            if state not in ('starting', 'running', 'stopping'):
                return self.result()
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError(f'Run {self.run_id} is still {state}')
            time.sleep(min(poll, remaining))

    def pause(self, *, request_id: str | None = None):
        return self._client.control(self.run_id, 'pause', _key(request_id))

    def resume(self, *, request_id: str | None = None, note: str = '', budget: dict | None = None):
        return self._client.control(self.run_id, 'resume', _key(request_id), note=note,
                                    budget={} if budget is None else budget)

    def cancel(self, *, request_id: str | None = None):
        return self._client.control(self.run_id, 'cancel', _key(request_id))

    def export_artifact(self, artifact_id: str, path: str | Path) -> Path:
        return _save(path, _json(self._client.artifact(self.run_id, artifact_id)))

    def export_report(self, path: str | Path) -> Path:
        return _save(path, self._client.report(self.run_id).encode('utf-8'))

    def export_project(self, path: str | Path) -> Path:
        return _save(path, self._client.project(self.run_id))


class AAWF:
    """Connect to a local dashboard or scoped caller server."""

    def __init__(self, token: str, port: int = 8765, *, request_timeout: float = 10):
        self._client = LocalClient(port, token, timeout=request_timeout)

    def health(self) -> dict[str, Any]:
        """Read authenticated service readiness without submitting work."""
        return self._client.health()

    def teams(self) -> list[dict[str, Any]]:
        """List host-approved layouts. Select with submit(goal, template=name)."""
        return self._client.teams()

    def attach(self, run_id: str) -> RunHandle:
        if not isinstance(run_id, str) or not re.fullmatch('[a-z0-9_]+', run_id):
            raise ValueError('Invalid run ID')
        return RunHandle(run_id, self._client)

    def submit(self, goal: str, *, request_id: str | None = None, **settings) -> RunHandle:
        key = _key(request_id)
        run = self._client.submit(dict(settings, objective=goal, request_id=key))
        return RunHandle(run, self._client, key)

    def swarm(self, goal: str, approaches: list[str], *, exchange: str = 'autonomous',
              completion: str = 'strict', team: dict | None = None, **settings) -> RunHandle:
        """Submit a collaborative swarm with explicit worker approaches."""
        options = dict(team or {})
        if 'approaches' in options or 'swarm_exchange' in settings or 'swarm_completion' in settings:
            raise ValueError('Specify approaches, exchange and completion only once')
        return self.submit(goal, preset='collaborative_swarm', team=dict(options, approaches=approaches),
                           swarm_exchange=exchange, swarm_completion=completion, **settings)

    def demo(self, *, request_id: str | None = None) -> RunHandle:
        key = _key(request_id)
        return RunHandle(self._client.submit(dict(kind='demo', request_id=key)), self._client, key)
