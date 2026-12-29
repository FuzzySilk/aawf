"""Dashboard model catalogs and worker backends. Secrets stay on the host."""
import http.client
import json
import os
from pathlib import Path
import re
import tempfile
from threading import Lock
from urllib.parse import quote

from .config import read_env
from .models import positive
from .ollama import OllamaProvider, INSTRUCTIONS
from .providers import ACTION_FORMAT, OpenAIProvider, ProviderError, REASONING_EFFORTS
from .store import canonical

KEYS = {'groq':'GROQ_API_KEY', 'openai':'OPENAI_API_KEY', 'anthropic':'ANTHROPIC_API_KEY', 'xai':'XAI_API_KEY'}
HOSTS = {'groq':'api.groq.com', 'openai':'api.openai.com', 'anthropic':'api.anthropic.com', 'xai':'api.x.ai'}
ENV_LOCK = Lock()


def check_provider(provider, value):
    # A pasted key for another service must never be transmitted during a scan.
    for prefix, owner in (('sk-ant-', 'anthropic'), ('sk-', 'openai'), ('xai-', 'xai'), ('gsk_', 'groq')):
        if value.startswith(prefix):
            if provider != owner:
                raise ValueError('Key format belongs to another provider.')
            return


def credential(provider, path):
    key = KEYS[provider]
    value = os.environ.get(key, read_env(path).get(key, '')).strip()
    if not re.fullmatch(r'[!-~]{1,1024}', value):
        raise ValueError(f'Set {key} in the dashboard environment file.')
    check_provider(provider, value)
    return value


def save_key(path, provider, value):
    if provider not in KEYS or not isinstance(value, str) or not re.fullmatch(r'[A-Za-z0-9_.=-]{8,1024}', value):
        raise ValueError('Check the provider and API key format.')
    key = KEYS[provider]
    check_provider(provider, value)
    if key in os.environ:
        raise ValueError(f'{key} is set in the process environment. Update it there.')
    with ENV_LOCK:
        if path.name != '.env' or path.is_symlink() or path.exists() and (not path.is_file() or path.stat().st_nlink != 1):
            raise ValueError('Use a regular, unlinked environment file.')
        read_env(path)
        original = path.read_bytes() if path.exists() else b''
        text = original.decode('utf-8-sig')
        pattern = rf'(?m)^[ \t]*(?:export[ \t]+)?{key}[ \t]*=[^\r\n]*'
        entry = key + '=' + value
        updated, count = re.subn(pattern, entry, text)
        if not count:
            newline = '\r\n' if '\r\n' in text else '\n'
            updated = text + (newline if text and not text.endswith('\n') else '') + entry + newline
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
        try:
            temp.write_bytes(updated.encode('utf-8-sig' if original.startswith(b'\xef\xbb\xbf') else 'utf-8'))
            if read_env(temp).get(key) != value or (path.read_bytes() if path.exists() else b'') != original:
                raise ValueError('Settings changed. Retry after checking the environment file.')
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


def request(provider, endpoint, key=None, payload=None, timeout=12):
    headers = {'Content-Type':'application/json'}
    if provider == 'ollama':
        conn = http.client.HTTPConnection('127.0.0.1', 11434, timeout=timeout)
    else:
        conn = http.client.HTTPSConnection(HOSTS[provider], timeout=timeout)
        if provider == 'anthropic':
            headers.update({'x-api-key':key, 'anthropic-version':'2023-06-01'})
        else:
            headers['Authorization'] = 'Bearer ' + key
    try:
        body = canonical(payload).encode() if payload is not None else None
        if provider == 'groq':
            endpoint = '/openai' + endpoint
        conn.request('POST' if body else 'GET', endpoint, body, headers)
        reply = conn.getresponse()
        if reply.status != 200:
            raise ProviderError('Provider rejected request', details=f'{provider} HTTP {reply.status}.',
                                diagnostics={'http_status':reply.status})
        body = reply.read(4_194_305)
        if len(body) > 4_194_304:
            raise ValueError('Oversized response')
        data = json.loads(body)
        if not isinstance(data, dict):
            raise ValueError('Expected object')
        return data
    except (ValueError, OSError, http.client.HTTPException):
        raise ProviderError('Provider connection failed', details=f'Check {provider} connection and timeout.') from None
    finally:
        conn.close()


def valid_id(name):
    return (isinstance(name, str) and re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9_./:-]{0,199}', name)
            and 'multi-agent' not in name.lower() and not name.lower().startswith(('sk-', 'xai-', 'gsk_', 'groq/compound')))


def discover(provider, path):
    if provider == 'ollama':
        rows = request(provider, '/api/tags').get('models', [])
        ids = [r.get('name') for r in rows if isinstance(r, dict) and not r.get('remote_model')
               and not r.get('remote_host') and 'cloud' not in str(r.get('name')).lower()]
    else:
        key = credential(provider, path)
        endpoint = '/v1/models'
        ids = []
        for _ in range(10):
            data = request(provider, endpoint, key)
            ids.extend(r.get('id') for r in data.get('data', []) if isinstance(r, dict) and r.get('id') != key)
            if provider != 'anthropic' or not data.get('has_more') or not data.get('last_id'):
                break
            endpoint = '/v1/models?after_id=' + quote(data['last_id'], safe='')
    return sorted({name for name in ids if valid_id(name) and not re.search(
        r'embed|tts|audio|dall-e|image|imagine|whisper|transcri|realtime|moderation|sora|guard|playai|orpheus', name, re.I)})


def worker_routes(raw, count):
    if not isinstance(raw, dict):
        raise ValueError('Worker models must be keyed by worker number.')
    result = {}
    for number, spec in raw.items():
        if number not in {str(i+1) for i in range(count)}:
            raise ValueError('Choose an existing fixed worker for each model.')
        if not isinstance(spec, dict) or set(spec) - {'provider','model','input_price','output_price','reasoning_effort'}:
            raise ValueError('Invalid worker model settings.')
        provider = spec.get('provider')
        if provider not in (*KEYS, 'ollama') or not valid_id(spec.get('model')):
            raise ValueError('Choose a supported provider and model ID.')
        effort = spec.get('reasoning_effort')
        if effort is not None and (provider != 'openai' or effort not in REASONING_EFFORTS):
            raise ValueError('Worker effort overrides require OpenAI.')
        if provider == 'ollama':
            OllamaProvider(spec['model'])
            result[number] = dict(provider=provider, model=spec['model'])
        else:
            for field in ('input_price','output_price'):
                positive(spec.get(field), field)
            result[number] = dict(spec, reasoning_effort=effort)
    return result


class RemoteWorker(OpenAIProvider):
    """Translate a single forced function call into the existing validated AAWF envelope."""
    def __init__(self, provider, **settings):
        if provider not in ('anthropic', 'groq', 'xai') or not settings.get('api_key'):
            raise ValueError('Remote workers require their own credentials.')
        check_provider(provider, settings['api_key'])
        super().__init__(**settings)
        self.provider = provider

    def _payload(self, context, limit):
        text = self._input(context)
        system = ('Act as one AAWF worker. Call aawf_action once. Encode the arguments object as a JSON '
                  'string in arguments_json. Only the host executes actions. Use actual IDs from context.\n'
                  + INSTRUCTIONS.partition('Action signatures follow.')[2])
        tool = dict(name='aawf_action', description='Submit one AAWF action.')
        messages = [dict(role='user', content=text)]
        if self.provider == 'anthropic':
            return dict(model=self.model, max_tokens=limit, system=system, messages=messages,
                        tools=[dict(tool, input_schema=ACTION_FORMAT['schema'])],
                        tool_choice=dict(type='tool', name='aawf_action', disable_parallel_tool_use=True))
        return dict(model=self.model, max_tokens=limit, messages=[dict(role='system',content=system), *messages],
                    tools=[dict(type='function',function=dict(tool,parameters=ACTION_FORMAT['schema']))],
                    tool_choice=dict(type='function',function=dict(name='aawf_action')))

    def _request(self, context, max_output_tokens):
        claude = self.provider == 'anthropic'
        reply = request(self.provider, '/v1/messages' if claude else '/v1/chat/completions',
                        self._key, self._payload(context,max_output_tokens), self.timeout)
        raw = reply.get('usage')
        try:
            if claude:
                inputs = raw['input_tokens'] + raw.get('cache_read_input_tokens',0) + raw.get('cache_creation_input_tokens',0)
                outputs = raw['output_tokens']
            else:
                inputs = raw['prompt_tokens']
                outputs = max(raw['completion_tokens'], raw['total_tokens'] - inputs)
            if any(type(n) is not int or n < 0 for n in (inputs, outputs)):
                raise ValueError()
            usage = self._usage(inputs, outputs)
        except (TypeError, KeyError, ValueError, OverflowError):
            raise ProviderError('Missing provider usage',code='missing_usage') from None
        try:
            if claude:
                block, = [b for b in reply['content'] if b['type']=='tool_use']
                complete = reply['stop_reason']=='tool_use'
                name, arguments = block['name'], canonical(block['input'])
            else:
                choice, = reply['choices']
                call, = choice['message']['tool_calls']
                complete = choice['finish_reason']=='tool_calls'
                name, arguments = call['function']['name'], call['function']['arguments']
            if name != 'aawf_action' or not isinstance(arguments,str):
                raise ValueError()
        except (KeyError, TypeError, ValueError):
            raise ProviderError('Expected one action',usage,code='invalid_action',retryable=True) from None
        return self._parse_response(dict(status='completed' if complete else 'incomplete',
            usage=dict(input_tokens=inputs,output_tokens=outputs),
            output=[dict(type='function_call',name=name,arguments=arguments)]),context)


def backends(routes, path, settings, openai_factory):
    result = {}
    for number, spec in routes.items():
        provider = spec['provider']
        options = {k:v for k,v in spec.items() if k != 'provider'}
        if provider == 'ollama':
            backend = OllamaProvider(spec['model'], worker=True, timeout=max(90, settings.get('timeout', 30)))
        elif provider == 'openai':
            backend = openai_factory(**{**settings, **options})
        else:
            backend = RemoteWorker(provider, **options, api_key=credential(provider, path),
                                   timeout=settings.get('timeout', 30))
        result[number] = backend
    return result
