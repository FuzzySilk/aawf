"""Standalone supervisor for one scoped loopback caller."""
from contextlib import closing, contextmanager
from dataclasses import asdict
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import secrets
import signal
import threading


def add_arguments(parser):
    parser.add_argument('--service-dir', type=Path, default=Path('data/service'),
                        help='Private configuration and persistent run directory')
    parser.add_argument('--env-file', type=Path, help='Provider settings for live startup (default .env)')
    actions = parser.add_mutually_exclusive_group()
    actions.add_argument('--init', action='store_true', help='Create a demo configuration and private caller key')
    actions.add_argument('--check', action='store_true', help='Check the running service without spending credit')
    actions.add_argument('--stop', action='store_true', help='Request a local graceful stop')
    parser.add_argument('--live', action='store_true', help='With --init, configure live work instead of scripted demos')
    parser.add_argument('--port', type=int, help='Port for --init (default 8766)')


def _private_file(path, text):
    def private(name, flags):
        return os.open(name, flags, 0o600)

    with open(path, 'x', encoding='utf-8', opener=private) as stream:
        stream.write(text)


def initialize(directory, port, live):
    from .models import Budget
    from .tools import FileWorkspace

    if not 1 <= port <= 65535:
        raise ValueError('Choose a port from 1 through 65535')
    config = dict(version=1, mode='live' if live else 'demo', port=port,
                  grant=dict(max_runs=1 if live else 10, allow_swarm=live, allow_files=False,
                             allow_python=False, worker_catalog={}, role_catalog={},
                             budget=asdict(Budget(max_agents=6, max_external_cost=1 if live else 0))))
    FileWorkspace(directory.parent)
    directory.mkdir(mode=0o700, exist_ok=True)
    root = FileWorkspace(directory)
    key = root.path('caller.key')
    settings = root.path('service.json')
    if key.exists() or settings.exists():
        raise ValueError('Service configuration already exists. Choose another private directory.')
    _private_file(key, secrets.token_urlsafe(32) + '\n')
    _private_file(settings, json.dumps(config, indent=2) + '\n')
    print(f"Initialized {config['mode']} service in {root.root}. Keep caller.key private.")


def _unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError('Duplicate service configuration key')
    return dict(pairs)


def load(directory):
    from .caller_host import CallerGrant
    from .models import Budget
    from .tools import FileWorkspace

    if not directory.is_dir():
        raise ValueError('Initialize the service directory with --init first')
    root = FileWorkspace(directory)
    token = root.read('caller.key').strip()
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', token):
        raise ValueError('Invalid caller.key')
    try:
        data = json.loads(root.read('service.json').lstrip('\ufeff'), object_pairs_hook=_unique)
        if (not isinstance(data, dict) or set(data) != {'version', 'mode', 'port', 'grant'}
                or type(data['version']) is not int or data['version'] != 1
                or data['mode'] not in ('demo', 'live')
                or type(data['port']) is not int or not 1 <= data['port'] <= 65535):
            raise ValueError
        limits = data['grant'].pop('budget')
        if 'max_external_cost' not in limits or 'max_runs' not in data['grant']:
            raise ValueError
        grant = CallerGrant(Budget(**limits), **data['grant'])
    except (ValueError, TypeError, KeyError, AttributeError, RecursionError, OverflowError):
        raise ValueError('Invalid service.json. Check version, mode, port, grants, catalog and budget.') from None
    return root, token, data['port'], data['mode'], grant


@contextmanager
def _signals(stop):
    previous = {}
    try:
        if threading.current_thread() is threading.main_thread():
            for sig in (signal.SIGINT, signal.SIGTERM):
                previous[sig] = signal.signal(sig, lambda *_: stop.set())
        yield
    finally:
        for sig, handler in previous.items():
            signal.signal(sig, handler)


def execute_service(args):
    from .caller_host import caller_server
    from .config import openai_settings
    from .local_client import LocalClient
    from .request_journal import RequestJournal, RequestConflict
    from argparse import Namespace

    if args.init:
        initialize(args.service_dir, 8766 if args.port is None else args.port, args.live)
        return 0
    if args.live or args.port is not None:
        raise ValueError('--live and --port apply only to --init')
    root, token, port, mode, grant = load(args.service_dir)
    if args.check or args.stop:
        try:
            info = LocalClient(port, token, timeout=3).health()
        except (OSError, HTTPException, ValueError, KeyError):
            raise ValueError('Service health check failed. Check the listener, port and caller key.') from None
        if (not isinstance(info, dict) or info.get('version') != 1 or info.get('mode') != mode
                or not re.fullmatch('[0-9a-f]{32}', str(info.get('instance')))):
            raise ValueError('Expected this standalone service')
        if args.check:
            print(json.dumps(info))
            return 0 if info.get('ready') else 1
        root.path('stop-' + info['instance']).touch(exist_ok=True)
        print('Shutdown requested. Wait for the host to finish pausing active work.')
        return 0

    if mode == 'live':
        openai_settings(Namespace(env_file=args.env_file, model=None, input_price=None,
                                  output_price=None, reasoning_effort=None))
    stop = threading.Event()
    try:
        lease = RequestJournal(root.root).lease()
    except RequestConflict:
        raise ValueError('Another service owns this directory') from None
    with _signals(stop), closing(lease):
        from .callbacks import load_target
        target = load_target(root, port, token)
        with caller_server(root.path('runs'), mode, token, grant, port=port, env_file=args.env_file,
                           demo_only=mode == 'demo', demo_delay=.05, team_root=root, callback_target=target) as server:
            server.service_id = secrets.token_hex(16)
            server.service_mode = mode
            marker = root.path('stop-' + server.service_id)
            server.daemon_threads = False
            server.timeout = .2
            print(f'AAWF {mode} service ready on 127.0.0.1:{port}. Ctrl+C to stop.', flush=True)
            while not stop.is_set() and not marker.exists():
                server.handle_request()
            print('Stopping listener and pausing active work.', flush=True)
            marker.unlink(missing_ok=True)
    print('Service stopped.', flush=True)
    return 0
