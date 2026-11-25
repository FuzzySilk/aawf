import http.client
import io
import json
import os
import socket
import ssl
import unittest
import urllib.error
from types import SimpleNamespace
from unittest.mock import patch

from aawf.config import openai_settings, request_timeout
from aawf.providers import OpenAIProvider, ProviderError


class TransportTests(unittest.TestCase):
    def test_fixed_categories_and_safe_details(self):
        cases = [(TimeoutError('private'), 'timeout'), (socket.gaierror('private'), 'dns'),
                 (ssl.SSLError('private'), 'tls'), (ConnectionResetError('private'), 'connection_reset'),
                 (ConnectionRefusedError('private'), 'connection_refused'),
                 (ConnectionAbortedError('private'), 'connection_aborted'),
                 (http.client.IncompleteRead(b'private'), 'incomplete_read'),
                 (http.client.RemoteDisconnected('private'), 'remote_disconnect'),
                 (ValueError('private'), 'transport_other'),
                 (urllib.error.URLError('private'), 'transport_other'),
                 (urllib.error.URLError(TimeoutError('private')), 'timeout')]
        provider = OpenAIProvider('model', 1, 1, api_key='private', timeout=90)
        for exc, category in cases:
            with self.subTest(category=category), patch('urllib.request.OpenerDirector.open', side_effect=exc) as opened:
                with self.assertRaises(ProviderError) as caught: provider._request({}, 100)
                error = caught.exception
                self.assertEqual(error.code, 'transport'); self.assertIsNone(error.usage)
                self.assertFalse(error.retryable)
                self.assertEqual(error.diagnostics['transport_failure_category'], category)
                self.assertEqual(error.diagnostics['request_phase'], 'opening')
                self.assertEqual(error.diagnostics['configured_timeout_seconds'], 90)
                self.assertGreaterEqual(error.diagnostics['elapsed_seconds'], 0)
                self.assertNotIn('private', error.safe_message + json.dumps(error.diagnostics))
                self.assertEqual(opened.call_count, 1)
                self.assertEqual(opened.call_args.kwargs['timeout'], 90)

    def test_body_read_failures_and_http_metadata(self):
        provider = OpenAIProvider('model', 1, 1, api_key='private')
        class SlowBody(io.BytesIO):
            def read(self, *args): raise TimeoutError('private')
        with patch('urllib.request.OpenerDirector.open', return_value=SlowBody()):
            with self.assertRaises(ProviderError) as caught: provider._request({}, 100)
            self.assertEqual(caught.exception.diagnostics['request_phase'], 'reading_response')
            self.assertEqual(caught.exception.diagnostics['transport_failure_category'], 'timeout')
        for body, category in [(b'private-invalid', 'response_json_decode'), (b'\xff', 'response_encoding')]:
            with patch('urllib.request.OpenerDirector.open', return_value=io.BytesIO(body)):
                with self.assertRaises(ProviderError) as caught: provider._request({}, 100)
                self.assertEqual(caught.exception.diagnostics['request_phase'], 'reading_response')
                self.assertEqual(caught.exception.diagnostics['transport_failure_category'], category)
                self.assertNotIn('private', caught.exception.safe_message)
        failure = urllib.error.HTTPError('https://private', 429, 'private', {}, io.BytesIO(b'private'))
        with patch('urllib.request.OpenerDirector.open', side_effect=failure):
            with self.assertRaises(ProviderError) as caught: provider._request({}, 100)
            self.assertEqual(caught.exception.diagnostics['request_phase'], 'opening')
            self.assertNotIn('private', caught.exception.safe_message + json.dumps(caught.exception.diagnostics))
        failure = urllib.error.HTTPError('https://private', 400, 'private', {}, io.BytesIO(json.dumps({
            'error': {'param': 'tools[9].parameters.private', 'code': 'invalid_function_parameters',
                      'message': 'private candidate text'}}).encode()))
        with patch('urllib.request.OpenerDirector.open', side_effect=failure):
            with self.assertRaises(ProviderError) as caught: provider._request({}, 100)
            diag = caught.exception.diagnostics
            self.assertEqual((diag['http_status'], diag['parameter_category'], diag['api_code']),
                             (400, 'tools', 'invalid_function_parameters'))
            self.assertNotIn('private', caught.exception.safe_message + json.dumps(diag))

    def test_timeout_configuration_precedence_and_safe_validation(self):
        args = SimpleNamespace(env_file=None, model=None, input_price=None, output_price=None)
        file = {'OPENAI_API_KEY': 'private', 'AAWF_MODEL': 'model', 'AAWF_INPUT_PRICE': '1', 'AAWF_OUTPUT_PRICE': '1'}
        with patch.dict(os.environ, {}, clear=True), patch('aawf.config.read_env', return_value=file):
            self.assertNotIn('timeout', openai_settings(args))
            file['AAWF_REQUEST_TIMEOUT'] = '45'
            self.assertEqual(openai_settings(args)['timeout'], 45)
            os.environ['AAWF_REQUEST_TIMEOUT'] = '60'
            self.assertEqual(openai_settings(args)['timeout'], 60)
            args.request_timeout = 90
            self.assertEqual(openai_settings(args)['timeout'], 90)
        for value in (True, 0, -1, 301, float('nan'), float('inf'), 'private'):
            with self.subTest(value=value), self.assertRaises(ValueError) as caught: request_timeout(value)
            self.assertNotIn('private', str(caught.exception))
