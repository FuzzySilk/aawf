import json
import tempfile
import unittest
from dataclasses import asdict, replace
from pathlib import Path
from unittest.mock import AsyncMock

from aawf.continuation import load_checkpoint, restore_controller
from aawf.models import Budget, Features, Task
from aawf.providers import Decision, OpenAIProvider
from aawf.run_manifest import manifest_markdown, run_manifest, session_configuration, task_settings
from aawf.runtime import Controller
from aawf.store import Store
from aawf.tools import Registry, Tool
from examples.live_worker_recovery import BoundedProvider


class ManifestTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = Store(Path(folder.name) / 'trace.sqlite')
        self.addCleanup(self.store.close)
        self.task = Task('Inspect a fixture', features=Features(mode='single'), require_verification=False,
                         budget=Budget(max_external_cost=1.0))

    def provider(self, model, reasoning):
        backend = OpenAIProvider(model, 1, 2, 'private-fixture-key', reasoning_effort=reasoning)
        backend.next = AsyncMock(return_value=Decision('report_blocker', {'reason': 'Fixture stopped'}))
        return backend

    async def test_runtime_settings_belong_to_their_own_session(self):
        first = Controller(self.task, self.provider('model-a', None), self.store)
        await first.run()
        state = load_checkpoint(self.store, first.id)
        second = Controller(self.task, self.provider('model-b', 'medium'), self.store)
        restore_controller(second, state, replace(self.task.budget, max_external_cost=2))
        await second.run()
        events = self.store.events(first.id)
        data = {'task_id': first.id, 'integrity': self.store.verify_integrity(), 'events': events}
        result = run_manifest(data)
        a, b = result['sessions']
        self.assertEqual([a['outcome'], b['outcome']], ['blocked', 'blocked'])
        self.assertEqual(a['runtime']['routes']['all agents']['model'], 'model-a')
        self.assertIsNone(a['runtime']['routes']['all agents']['reasoning_effort'])
        self.assertEqual(b['runtime']['routes']['all agents']['reasoning_effort'], 'medium')
        self.assertIn('settings.budget.max_external_cost', b['changed_fields'])
        self.assertEqual(result['lifetime_roles'], {'lead': 1})
        self.assertEqual(a['agents_created'], [first.root_id])
        self.assertEqual(b['agents_created'], [])
        self.assertEqual(a['agent_requests'], b['agent_requests'])
        self.assertNotIn('private-fixture-key', json.dumps(events))
        # A continuation after an upgrade only knows its own provider configuration.
        old = next(e for e in events if e['event_type'] == 'SESSION_CONFIGURED')
        historical = run_manifest({**data, 'events': [e for e in events if e != old]})
        self.assertIsNone(historical['sessions'][0]['runtime'])
        self.assertIn('were not recorded', ' '.join(manifest_markdown(historical)))
        self.assertEqual(run_manifest({**data, 'integrity': False})['sessions'], [])

    def test_mixed_router_and_grants_are_credential_free(self):
        provider = BoundedProvider(self.provider('model-a', 'medium'), 8)
        controller = Controller(self.task, provider, self.store, Registry([Tool('inspect', 'private details', str)]))
        record = session_configuration(controller)
        self.assertEqual(record['session_call_cap'], 8)
        self.assertEqual(set(record['routes']), {'lead', 'worker', 'verifier'})
        self.assertEqual(record['tools']['inspect']['permission'], 'AUTO')
        for value in ('private-fixture-key', 'private details'):
            self.assertNotIn(value, json.dumps(record))

    def test_input_fingerprints_and_requested_population(self):
        task = asdict(self.task)
        task.update(fixed_subtasks=['Design', 'Test'], features={'mode': 'fixed'},
                    worker_briefs=[{'worker': 1, 'text': 'private brief'}],
                    context={'custom': 'private context', 'project_input': {'files': [
                        {'path': 'app.py', 'sha256': 'file digest', 'body': 'private source'}]}})
        settings = task_settings(task)
        self.assertEqual(settings['requested_workers'], 2)
        self.assertEqual(settings['communication'], 'parent/child messages')
        self.assertEqual(settings['task_context']['project_input']['files'][0]['path'], 'app.py')
        self.assertNotIn('private', json.dumps(settings))
        task['context']['custom'] = 'changed'
        self.assertNotEqual(settings['input_sha256']['custom'], task_settings(task)['input_sha256']['custom'])
