"""Pure file preflight shared by code-only and legacy schema deployments.

No Flask import, database connection, archive extraction or service mutation.
"""
import hashlib
import json
from pathlib import Path
import re
import tarfile

PROJECT = Path('/var/www/voca_app')
RELEASE_DIRECTORIES = frozenset({'app', 'tests', 'deploy', 'docs', 'scripts'})
RELEASE_ROOT_FILES = frozenset({
    'README.md', 'requirements.txt', 'requirements-web.txt', 'requirements-dev.txt',
    'pyproject.toml', 'package.json', 'package-lock.json', 'create_admin.py', 'init_db.py',
})


def checksum(path):
    digest = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def safe_path(root, name):
    """Accept only canonical, regular paths without symlinked parents."""
    root, path = Path(root).resolve(), Path(name)
    if (not name or path.is_absolute() or '..' in path.parts
            or path.as_posix() != name
            or (name not in RELEASE_ROOT_FILES and path.parts[0] not in RELEASE_DIRECTORIES)):
        raise RuntimeError('Invalid release path')
    target = root
    for part in path.parts:
        target = target / part
        if target.is_symlink():
            raise RuntimeError('Symlink in release path: ' + name)
    if not target.resolve().is_relative_to(root):
        raise RuntimeError('Release path leaves its root')
    return target


def validate_retirements(stage, project=PROJECT):
    """Only remove explicitly reviewed, unchanged files absent from the candidate.

    Never infer deletions by comparing directories: production uploads, databases
    and environment files are not part of a Git source archive.
    """
    manifest = Path(stage) / 'retire-manifest.json'
    if not manifest.exists():
        return {}
    retired = json.loads(manifest.read_text())
    if not isinstance(retired, dict):
        raise RuntimeError('Retirement requires a path/checksum map')
    for name, expected in retired.items():
        source, target = safe_path(stage, name), safe_path(project, name)
        if source.exists():
            raise RuntimeError('Cannot retire a candidate file: ' + name)
        if not isinstance(expected, str) or not re.fullmatch(r'[0-9a-f]{64}', expected):
            raise RuntimeError('Retirement requires an existing file checksum')
        if not target.is_file() or checksum(target) != expected:
            raise RuntimeError('Retired file changed since review: ' + name)
    return retired


def validate_release(stage, project=PROJECT):
    """Reject missing guards, duplicate paths, drift or substituted payloads."""
    stage, project = Path(stage).resolve(), Path(project).resolve()
    expected = json.loads((stage / 'server-manifest.json').read_text())
    with tarfile.open(stage / 'release.tar.gz') as bundle:
        entries = bundle.getmembers()
        files = [entry.name for entry in entries]
        if (not isinstance(expected, dict) or not files
                or len(files) != len(set(files)) or set(files) != set(expected)
                or any(not entry.isfile() for entry in entries)):
            raise RuntimeError('Release requires one manifest guard per regular file')
        payload = {}
        for entry in entries:
            with bundle.extractfile(entry) as stream:
                digest = hashlib.sha256()
                for block in iter(lambda: stream.read(1024 * 1024), b''):
                    digest.update(block)
                payload[entry.name] = digest.hexdigest()
    for name in files:
        source, target = safe_path(stage, name), safe_path(project, name)
        if not source.is_file() or checksum(source) != payload[name]:
            raise RuntimeError('Staged file differs from archive: ' + name)
        previous = expected[name]
        if previous is not None and (not isinstance(previous, str) or not re.fullmatch(r'[0-9a-f]{64}', previous)):
            raise RuntimeError('Invalid preflight checksum')
        actual = checksum(target) if target.is_file() else None
        if actual != previous or (previous is None and target.exists()):
            raise RuntimeError('Production changed since preflight: ' + name)
    return files
