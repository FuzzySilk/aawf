import copy
import json
import sqlite3
from unittest.mock import patch

from aawf import Budget, LocalAPIError
from aawf.caller_host import CallerDashboard, CallerGrant
from aawf.gui import Dashboard, validate_request
from aawf.team_templates import STARTER, catalog
from aawf.tools import FileWorkspace
from tests.test_service import ServiceFixture


class TeamTests(ServiceFixture):
    def setUp(self):
        super().setUp()
        self.library = copy.deepcopy(STARTER)
        self.path = self.root / 'teams.json'
        self.workspace = FileWorkspace(self.root)
        self.grant = CallerGrant(Budget(max_agents=6), allow_swarm=True)
        self.save()

    def save(self):
        self.path.write_text(json.dumps(self.library))

    def test_roles_and_aliases_resolved_under_current_grant(self):
        self.library['roles']['skeptic']['model'] = 'review-worker'
        self.library['teams']['investigation']['role_models'] = {'lead':'expert'}
        self.save()
        grant = CallerGrant(Budget(max_agents=6), allow_swarm=True,
            worker_catalog={'review-worker':dict(provider='xai', model='worker-model', input_price=1, output_price=2)},
            role_catalog={'lead':{'expert':dict(model='lead-model', input_price=1, output_price=2)}})
        host = CallerDashboard(self.root/'test', grant, team_root=self.workspace)
        self.addCleanup(host.close)
        self.assertNotIn('input_price', json.dumps(host.teams()))
        request = dict(request_id='team-test-001', objective='Check the evidence', template='investigation')
        with patch.object(Dashboard, 'start', side_effect=validate_request):
            task = host.start(request)[2]
            self.assertEqual(task.context['worker_models']['2']['model'], 'worker-model')
            self.assertEqual(task.context['role_models']['lead']['model'], 'lead-model')
            self.assertEqual(task.context['swarm_completion'], 'accounted')
            self.assertTrue(task.require_verification)
            release = host.start(dict(request, template='release-plan'))[2]
            self.assertTrue(release.fixed_subtasks[0].startswith('Operations planner'))
            self.assertEqual(release.context['worker_models']['2']['model'], 'worker-model')
            for extra in [dict(worker_models={}), dict(team={}), dict(swarm_completion='strict'),
                          dict(template='missing'), dict(budget={'max_agents':5}), dict(artifact_only=False)]:
                with self.assertRaises(ValueError):
                    host.start(dict(request, **extra))
            host.grant = self.grant
            with self.assertRaises(ValueError):
                host.start(request)
            host.grant = CallerGrant(Budget())
            self.assertEqual(host.teams(), [])
            with self.assertRaises(ValueError):
                host.start(request)

    def test_invalid_library_fails_closed(self):
        for change in [dict(workers=['analyst','analyst']), dict(workers=['not-found','operator']),
                       dict(exchange='scheduled'), dict(verifier_slots=0), dict(verifier_slots=3),
                       dict(allow_python=True), dict(budget={}), dict(role_models={'lead':'bad'})]:
            self.library = copy.deepcopy(STARTER)
            self.library['teams']['investigation'].update(change)
            self.save()
            with self.subTest(change=change), self.assertRaises(ValueError):
                catalog(self.workspace, self.grant)
        self.path.write_text('{"version": 1, "version": 1}')
        with self.assertRaises(ValueError):
            catalog(self.workspace, self.grant)

    def test_real_sdk_retries_and_role_snapshot(self):
        self.command('--init', '--live', '--port', str(self.port))
        client = self.start(live=True)
        self.assertEqual([t['name'] for t in client.teams()], ['investigation', 'release-plan'])
        args = dict(goal='Check a rollout', template='investigation', request_id='saved-team-001')
        handle = client.submit(**args)
        self.assertEqual(client.submit(**args).run_id, handle.run_id)
        handle.pause()
        self.assertEqual(handle.wait(10, poll=.03).status, 'paused')
        self.library['roles']['analyst']['brief'] = 'This changed after the run.'
        self.save()
        with self.assertRaises(LocalAPIError) as exc:
            client.submit(**args)
        self.assertEqual(exc.exception.status, 409)
        handle.resume()
        handle.cancel()
        self.assertEqual(handle.wait(10, poll=.03).status, 'cancelled')
        self.stop()
        db = sqlite3.connect(next(self.root.rglob('trace.sqlite')).as_uri() + '?mode=ro', uri=True)
        try:
            events = [json.loads(row[0]) for row in db.execute('select body from events order by seq')]
        finally:
            db.close()
        briefs = [event['payload']['approach'] for event in events if event['event_type']=='EXPLORATION_ASSIGNED']
        self.assertEqual(len(briefs), 3)
        self.assertIn(STARTER['roles']['analyst']['brief'], briefs[0])
        self.assertIn('Critical reviewer', briefs[1])
        self.assertNotIn('This changed after the run.', json.dumps(events))
