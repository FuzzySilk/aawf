"""Measure local snapshot latency on an active synthetic trace, without model calls."""
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter

from aawf.gui import Dashboard, Run
from aawf.store import Store


def benchmark(turns=1000):
    with TemporaryDirectory() as tmp:
        dashboard = Dashboard(Path(tmp))
        directory = Path(tmp).resolve() / 'fixture'
        directory.mkdir()
        store = Store(directory / 'trace.sqlite')
        run = Run('fixture', directory, task_id='fixture', state='running',
                  created=datetime.now(timezone.utc).isoformat())
        dashboard.runs[run.id] = run
        try:
            store.event(run.id, 'TASK_STARTED', {'objective': 'Polling benchmark'})
            store.put(run.id, 'agent', dict(id='lead', role='lead'), 'AGENT_STARTED', 'lead')
            with store.db:
                for turn in range(turns):
                    for kind, payload in [('MODEL_REQUESTED', dict(reserved_tokens=64, reserved_cost=.01)),
                                          ('MODEL_COMPLETED', dict(cost=.001)),
                                          ('ACTION_REQUESTED', dict(action='publish_artifact')),
                                          ('ARTIFACT_PUBLISHED', dict(content='x' * 2048))]:
                        store._event(run.id, kind, payload, 'lead', token_cost=32 if kind == 'MODEL_COMPLETED' else 0)
            def poll():
                start = perf_counter()
                snapshot = dashboard.snapshot(run.id)
                return (perf_counter() - start) * 1000, snapshot

            cold, first = poll()
            idle = [poll()[0] for _ in range(9)]
            appended = []
            for _ in range(9):
                store.event(run.id, 'TOOL_CALLED', {'tool': 'read_file'}, 'lead')
                store.event(run.id, 'TOOL_COMPLETED', {}, 'lead')
                duration, snapshot = poll()
                appended.append(duration)
            full = dashboard.snapshot(run.id, full_events=True)
            assert snapshot['events'] == full['events'][-200:]
            assert snapshot['agent_timing']['rows'] == full['agent_timing']['rows']
            for key in snapshot['metrics'].keys() - {'elapsed'}:
                assert snapshot['metrics'][key] == full['metrics'][key], key
            print(f"{first['event_count']} initial events; first poll {cold:.1f} ms; "
                  f"median idle {median(idle):.1f} ms; median two new events {median(appended):.1f} ms")
        finally:
            store.close()
            dashboard.close()


if __name__ == '__main__':
    benchmark()
