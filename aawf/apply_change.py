"""Review and apply one explicitly selected change from an AAWF export."""
import difflib
import hashlib
import json
import os
from pathlib import Path
import re
import stat
from tempfile import NamedTemporaryFile
from zipfile import BadZipFile, ZipFile

from .project_inputs import validate_files, validate_paths
from .store import canonical
from .tools import FileWorkspace


def read_entry(archive, name, limit):
    matches = [entry for entry in archive.infolist() if entry.filename == name]
    if len(matches) != 1 or matches[0].file_size > limit:
        raise ValueError('Missing, duplicate or oversized change entry.')
    return archive.read(matches[0]).decode('utf-8')


def review_change(bundle, directory, name, confirm=None):
    validate_paths([name])
    if not directory.is_dir() or bundle.stat().st_size > 24_000_000:
        raise ValueError('Choose an existing checkout and a bounded changes ZIP.')
    workspace = FileWorkspace(directory)
    target = workspace.path(name)
    try:
        with ZipFile(bundle) as archive:
            report = json.loads(read_entry(archive, 'changes.json', 1_000_000))
            rows = [row for row in report['files'] if row['path'] == name]
            if len(rows) != 1:
                raise ValueError('Select exactly one changed file from the export.')
            row = rows[0]
            before, after = row['before_sha256'], row['after_sha256']
            kind = {(True,False):'added', (False,True):'deleted', (False,False):'modified'}.get((before is None, after is None))
            if not kind or kind != row['change'] or any(not re.fullmatch('[a-f0-9]{64}', h) for h in (before, after) if h is not None):
                raise ValueError('Invalid change manifest.')
            proposed = None
            if after is not None:
                proposed = read_entry(archive, 'files/' + name, workspace.max_bytes)
                validate_files({name:proposed})
                if hashlib.sha256(proposed.encode()).hexdigest() != after:
                    raise ValueError('Proposed bytes differ from the export manifest.')
    except (BadZipFile, KeyError, TypeError) as exc:
        raise ValueError('Invalid changes ZIP.') from exc
    original = workspace.read(name) if target.is_file() else None
    if target.exists() and not target.is_file():
        raise ValueError('Target must be a regular file.')
    actual = hashlib.sha256(original.encode()).hexdigest() if original is not None else None
    token = hashlib.sha256(canonical([str(workspace.root), name, before, after]).encode()).hexdigest()
    if confirm is not None and confirm != token:
        raise ValueError('Confirmation differs from the reviewed change.')
    if actual == after:
        return {'status':'already applied','path':name}
    if actual != before:
        raise ValueError('Local file differs from the imported baseline. Review local changes first.')
    if confirm is None:
        patch = difflib.unified_diff((original or '').splitlines(keepends=True), (proposed or '').splitlines(keepends=True),
                                     fromfile=name, tofile=name)
        return {'status':'preview','change':kind,'path':name,'before_sha256':before,'after_sha256':after,
                'diff':list(patch),'confirm':token}
    if proposed is None:
        target.unlink()
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(dir=target.parent, delete=False) as stream:
            temp = Path(stream.name)
        try:
            temp.write_bytes(proposed.encode())
            if original is None:
                os.link(temp, workspace.path(name))
            else:
                temp.chmod(stat.S_IMODE(target.stat().st_mode))
                os.replace(temp, workspace.path(name))
        finally:
            temp.unlink(missing_ok=True)
    return {'status':'applied','path':name}
