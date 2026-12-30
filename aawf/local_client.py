"""Small synchronous client for the versioned loopback API."""
import http.client
import json
from urllib.parse import quote


class LocalAPIError(ValueError):
    def __init__(self, status, message):
        self.status = status
        super().__init__(f'AAWF returned HTTP {status}: {message}')


class LocalClient:
    def __init__(self, port, token, timeout=10):
        self.port, self.token, self.timeout = port, token, timeout

    def _request(self, path, body=None, *, base="/api/v1/runs"):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=self.timeout)
        try:
            conn.request('GET' if body is None else 'POST', base + path,
                         json.dumps(body) if body is not None else None,
                         {'X-AAWF-Token': self.token, 'Content-Type': 'application/json'})
            response = conn.getresponse()
            raw = response.read()
            if response.status >= 400:
                raise LocalAPIError(response.status, json.loads(raw)['error'])
            if response.getheader('Content-Type', '') == 'application/zip':
                return raw
            return json.loads(raw) if response.getheader('Content-Type', '').startswith('application/json') else raw.decode('utf-8')
        finally:
            conn.close()

    def health(self):
        return self._request('/health', base='/api/v1')

    def teams(self):
        return self._request('/teams', base='/api/v1')['teams']

    def submit(self, task):
        return self._request('', {'version': 1, 'task': task})['run_id']

    def status(self, run):
        return self._request('/' + quote(run, safe='') + '/status')

    def control(self, run, action, request_id, **settings):
        if action not in {'pause', 'resume', 'cancel'}:
            raise ValueError('Unknown lifecycle action')
        return self._request('/' + quote(run, safe='') + '/' + action, dict(request_id=request_id, **settings))

    def result(self, run):
        return self._request('/' + quote(run, safe='') + '/result')

    def artifact(self, run, artifact_id):
        return self._request('/' + quote(run, safe='') + '/artifacts/' + quote(artifact_id, safe=''))['artifact']

    def project(self, run):
        return self._request('/' + quote(run, safe='') + '/project.zip')

    def report(self, run):
        return self._request('/' + quote(run, safe='') + '/report.md')
