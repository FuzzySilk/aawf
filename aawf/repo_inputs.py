"""Host-side import of explicitly selected public GitHub files."""
import http.client
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from urllib.parse import quote

from .project_inputs import MAX_BYTES, MAX_FILES, preview, validate_paths
from .tools import FileWorkspace


def read_public_file(path, limit):
    connection = http.client.HTTPSConnection('raw.githubusercontent.com', timeout=15)
    try:
        connection.request('GET', path, headers={'User-Agent':'AAWF-project-fetch'})
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f'GitHub source request returned HTTP {response.status}. Check the repository, commit and selected paths.')
        return response.read(limit + 1)
    finally:
        connection.close()


def fetch_selected(repository, commit, paths, output):
    if (not re.fullmatch(r'[A-Za-z0-9-]+/[A-Za-z0-9_.-]+', repository)
            or repository.split('/')[1] in {'.','..'} or not re.fullmatch(r'[0-9a-f]{40}', commit)):
        raise ValueError('Use a public GitHub owner/repository and a full lowercase commit SHA.')
    if not 1 <= len(paths) <= MAX_FILES:
        raise ValueError('Select between 1 and 200 paths.')
    validate_paths(paths)
    output = Path(output).absolute()
    for item in (output, *output.parents):
        FileWorkspace._reject_link(item)
    if output.exists() or not output.parent.is_dir():
        raise ValueError('Choose a new output directory in an existing parent.')
    files = {}
    remaining = MAX_BYTES
    for name in paths:
        limit = min(1_000_000, remaining)
        data = read_public_file(f'/{repository}/{commit}/{quote(name)}', limit)
        if len(data) > limit:
            raise ValueError('Selected remote source exceeds the import limit.')
        files[name] = data.decode('utf-8')
        remaining -= len(data)
    manifest = {'repository':repository, 'commit':commit, **preview(files)}
    with TemporaryDirectory(dir=output.parent) as temp:
        workspace = FileWorkspace(Path(temp) / 'project')
        for name, body in files.items():
            workspace.write(name, body)
        workspace.write('.aawf-origin.json', json.dumps(manifest, indent=2))
        workspace.root.rename(output)
    return manifest
