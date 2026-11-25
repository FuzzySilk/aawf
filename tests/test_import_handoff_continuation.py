import asyncio
import json
import tempfile
import unittest
from contextlib import closing, redirect_stdout
from io import StringIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aawf.continuation import save_checkpoint
from aawf.dependencies import environment
from aawf.gui import validate_request
from aawf.providers import Decision, Usage
from aawf.runtime import Controller
from aawf.sandbox import source_snapshot
from aawf.store import Store
from aawf.tools import FileWorkspace, Registry
from examples import continue_import_handoff as resume
from examples.import_handoff_repair import SEED_FILES, request


class ImportHandoffContinuation(unittest.IsolatedAsyncioTestCase):
    async def test_preview_replay_and_shared_accounting(self):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            task = validate_request(request(1.25))[2]
            image = environment('stdlib', 'sha256:' + 'e' * 64)
            task.context['execution_environment'] = image
            workspace = FileWorkspace(directory / 'files')
            for path, content in SEED_FILES.items():
                workspace.write(path, content)
            settings = dict(model='fixture', input_price=1., output_price=1., reasoning_effort='medium', timeout=90)
            resume.write(directory / 'provider.json', settings)
            with closing(Store(directory / 'trace.sqlite')) as store:
                c = Controller(task, None, store, Registry(workspace.tools()))
                root = c._new_agent(task.objective, role='lead')
                c.root_id = root.id
                c.runners[root.id].cancel()
                await asyncio.gather(c.runners[root.id], return_exceptions=True)
                c.emit('LIVE_WORKER_MODEL_REQUESTED', {'role':'lead'}, root)
                c.ledger.settle(c.ledger.reserve(root.id, 100, .1), 100, .1)
                digest = source_snapshot(workspace.root)[2]
                store.put(c.id, 'artifact', dict(id='program', author=root.id, type='program', title='Example',
                    objective='Example', evidence=[], content=dict(source_snapshot_sha256=digest)), 'ARTIFACT_CREATED')
                save_checkpoint(c, SimpleNamespace(elapsed_time=1, status='paused'))
                checkpoint = store.events()[-1]['event_id']
                resume.write(directory / 'result.json', dict(task_id=c.id, status='paused'))
                resume.write(directory / 'assessment.json', {})
                (directory / 'trace-report.md').write_text('before')
            args = SimpleNamespace(directory=directory, live=False, checkpoint=None, max_cost=1.25, max_live_calls=1)
            decision = Decision('report_blocker', {'reason':'Fixture review blocked'}, Usage(10, 5, .001))
            with (patch.object(resume, 'sandbox_status', return_value=dict(ready=True, execution_environment=image)),
                  patch.object(resume, 'openai_settings', return_value=dict(**settings, api_key='offline')),
                  patch.object(resume, 'connection_preflight') as network,
                  patch.object(resume.OpenAIProvider, 'next', new_callable=AsyncMock, return_value=decision) as model,
                  redirect_stdout(StringIO())):
                await resume.run(args)
                args.live = True
                with self.assertRaisesRegex(ValueError, 'checkpoint ID'):
                    await resume.run(args)
                args.checkpoint = checkpoint
                workspace.write('README.md', 'A different README')
                with self.assertRaisesRegex(ValueError, 'manifest matching the saved source'):
                    await resume.run(args)
                workspace.write('README.md', SEED_FILES['README.md'])
                with closing(Store.readonly(directory / 'trace.sqlite')) as store:
                    self.assertEqual(store.events()[-1]['event_id'], checkpoint)
                network.assert_not_called()
                model.assert_not_awaited()
                await resume.run(args)
                model.assert_awaited_once()
                outcome = json.loads((directory / 'assessment.json').read_text())
                self.assertTrue(outcome['integrity'])
                self.assertEqual(outcome['calls'], dict(lead=2, verifier=0, worker=0))
                self.assertAlmostEqual(outcome['cost']['external_cost'], .101)
                self.assertEqual((directory / 'continuations' / checkpoint / 'trace-report.md').read_text(), 'before')
