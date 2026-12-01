"""Host-owned dependency profiles; never install an agent's requirements file."""
import hashlib
import io
import json
import re
import tarfile

PROFILES = ('stdlib', 'yaml', 'versions')
LABEL = 'org.aawf.dependency-lock'
# Official PyPI 6.0.3 CPython 3.12 manylinux wheels: amd64 and arm64.
YAML_REQUIREMENTS = (
    'PyYAML==6.0.3 '
    '--hash=sha256:ba1cc08a7ccde2d2ec775841541641e4548226580ab850948cbfda66a1befcdc '
    '--hash=sha256:9149cad251584d5fb4981be1ecde53a1ca46c891a79788c0df828d2f166bda28\n'
)


LOCKS = {
    'stdlib': '',
    'yaml': YAML_REQUIREMENTS,
    'versions': 'packaging==25.0 --hash=sha256:29572ef2b1f17581046b3a2227d5c611fb25ec70ca1ba8554b24b0e69331a484\n',
}
LABELS = {'stdlib':'Standard library', 'yaml':'YAML / PyYAML 6.0.3', 'versions':'Release versions / packaging 25.0'}


def validate_profile(profile):
    if not isinstance(profile, str) or profile not in PROFILES:
        raise ValueError('Choose a host-approved Python profile: stdlib, yaml or versions')
    return profile


def profile_spec(profile):
    validate_profile(profile)
    requirements = LOCKS[profile]
    lock = hashlib.sha256(('aawf-python-profile-v1\n' + profile + '\n' + requirements).encode()).hexdigest()
    return {'profile': profile, 'packages': requirements.split()[:1],
            'lock_sha256': lock,
            'image': f'aawf-python-{profile}:' + lock[:16] if requirements else 'python:3.12-slim',
            'label': LABELS[profile]}


def environment(profile, image_id):
    if not isinstance(image_id, str) or not re.fullmatch(r'sha256:[0-9a-f]{64}', image_id):
        raise ValueError('Python environment requires an immutable image ID')
    spec = profile_spec(profile)
    return {k: spec[k] for k in ('profile', 'packages', 'lock_sha256')} | {'image_id': image_id}


def validate_environment(value):
    if not isinstance(value, dict) or value != environment(value.get('profile'), value.get('image_id')):
        raise ValueError('Saved Python environment does not match an approved profile; start a new run')
    return value


def execution_matches(task, result):
    expected = task.context.get('execution_environment')
    return expected is None or result.get('execution_environment') == expected


def export_metadata(value):
    if value is None:
        return {}
    validate_environment(value)
    return {'AAWF-runtime.json': json.dumps(value, indent=2) + '\n',
            'AAWF-requirements.txt': '# Versions used by the host-approved Python sandbox.\n' +
                '# Local installation is your choice; review the program before running it.\n' +
                '\n'.join(value['packages']) + '\n'}


def build_context(base_digest, profile='yaml'):
    """Two known files in memory: no working directory or project inputs."""
    if not re.fullmatch(r'python@sha256:[0-9a-f]{64}', base_digest):
        raise ValueError('Expected an inspected official Python base digest')
    spec = profile_spec(profile)
    checks = {
        'yaml': "import yaml; assert yaml.__version__ == '6.0.3'; assert yaml.safe_load('answer: 42') == {'answer': 42}",
        'versions': "import packaging; from packaging.version import Version; assert packaging.__version__ == '25.0'; assert Version('2.0rc1') < Version('2.0')",
    }
    dockerfile = (
        f'FROM {base_digest}\n'
        'COPY requirements.lock /opt/aawf-requirements.lock\n'
        'RUN python -I -m pip --isolated install --disable-pip-version-check --no-cache-dir '
        '--index-url https://pypi.org/simple --require-hashes --only-binary=:all: --no-deps '
        '--no-compile -r /opt/aawf-requirements.lock\n'
        f'RUN python -I -c "{checks[profile]}"\n'
        f'LABEL {LABEL}="{spec["lock_sha256"]}"\n'
    )
    stream = io.BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as archive:
        for name, body in {'Dockerfile': dockerfile, 'requirements.lock': LOCKS[profile]}.items():
            data = body.encode()
            info = tarfile.TarInfo(name); info.size = len(data); info.mode = 0o644
            archive.addfile(info, io.BytesIO(data))
    return stream.getvalue()


async def prepare_profile(profile):
    """Explicit host CLI operation only; setup uses the network, runs do not."""
    from .sandbox import _probe, sandbox_status, capture_command
    validate_profile(profile)
    if profile == 'stdlib':
        raise ValueError('Prepare the base image with: docker pull python:3.12-slim')
    base = sandbox_status()
    if not base['ready']:
        raise ValueError(base['message'])
    metadata = _probe('image', 'inspect', base['image_id'], '--format', '{{json .}}')
    try:
        info = json.loads(metadata.stdout)
        if metadata.returncode or info['Architecture'] not in {'amd64', 'arm64'}:
            raise ValueError()
        digest = next(x for x in info['RepoDigests'] if re.fullmatch(r'python@sha256:[0-9a-f]{64}', x))
    except (ValueError, KeyError, TypeError, StopIteration):
        raise ValueError('Package setup requires an official Python 3.12-slim image for amd64 or arm64; pull it first') from None
    result = await capture_command(['docker', 'build', '--pull=false', '--network=default',
        '--tag', profile_spec(profile)['image'], '-'], data=build_context(digest, profile), timeout=240, limit=48000)
    if result['exit_code'] != 0 or result['stopped_reason']:
        raise ValueError('Dependency image setup failed. Check Docker, internet access and amd64/arm64 support. No task was started; retry sandbox-prepare. Build output is not sent to agents.')
    status = sandbox_status(profile)
    if not status['ready']:
        raise ValueError(status['message'])
    return status
