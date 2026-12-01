from contextlib import ExitStack
import http.client
import json
import secrets
import tempfile
import threading
import time
import unittest

from aawf import Budget
from aawf.caller_host import CallerGrant, caller_server
from tests.test_gui import SETTINGS, WaitingProvider


class CallerHostTests(unittest.TestCase):
    def test_only_own_runs_and_host_granted_actions_are_available(self):
        with tempfile.TemporaryDirectory() as folder, ExitStack() as stack:
            def host(name):
                token = secrets.token_urlsafe(32)
                server = stack.enter_context(caller_server(folder, name, token,
                    CallerGrant(Budget(max_external_cost=.1)), settings_loader=lambda: SETTINGS,
                    live_factory=lambda **_: WaitingProvider()))
                thread = threading.Thread(target=server.serve_forever, kwargs={'poll_interval':.02})
                thread.start()
                stack.callback(thread.join)
                stack.callback(server.shutdown)
                return server.server_port, token

            def request(host, path, body=None):
                port, token = host
                conn = http.client.HTTPConnection('127.0.0.1', port, timeout=5)
                try:
                    conn.request('GET' if body is None else 'POST', path,
                                 json.dumps(body) if body is not None else None,
                                 {'X-AAWF-Token':token, 'Content-Type':'application/json'})
                    response = conn.getresponse()
                    payload = response.read()
                    self.assertNotIn(SETTINGS['api_key'].encode(), payload)
                    return response.status, json.loads(payload)
                finally:
                    conn.close()

            a, b = host('A'), host('B')
            base = '/api/v1/runs'
            task = {'objective':'Check the local caller boundary', 'request_id':'client-operation'}
            submit = lambda h, data: request(h, base, {'version':1,'task':data})
            self.assertEqual(request(a, '/')[0], 404)
            self.assertEqual(request(a, '/api/config')[0], 404)
            self.assertEqual(submit((a[0], b[1]), task)[0], 403)
            for extension in ({'python_sandbox':True}, {'budget':{'max_external_cost':3}},
                              {'role_models':{}}, {'mode':'single'}):
                self.assertEqual(submit(a, {**task, **extension})[0],400)
            status, result = submit(a, task)
            self.assertEqual(status,202)
            run = base+'/'+result['run_id']
            self.assertEqual(request(b, run+'/status')[0],404)
            self.assertEqual(request(b, run+'/report.md')[0],404)
            self.assertEqual(request(a, run+'/pause', {'request_id':'client-pause'})[0],202)
            for _ in range(100):
                if request(a, run+'/status')[1]['status']=='paused':
                    break
                time.sleep(.03)
            self.assertEqual(request(a, run+'/status')[1]['status'],'paused')
            self.assertEqual(request(a, run+'/resume', {'request_id':'client-resume','budget':{'max_external_cost':2}})[0],400)
            self.assertEqual(submit(a,dict(task,request_id='second-task'))[0],400)
            self.assertEqual(submit(a,task)[1],result)
            self.assertNotEqual(submit(b,task)[1]['run_id'],result['run_id'])
