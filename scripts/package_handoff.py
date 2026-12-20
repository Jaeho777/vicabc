"""Build a verified source ZIP from a clean Git commit, never the working folder.

Usage: python scripts/package_handoff.py /absolute/private-or-shared/output
The ZIP contains public source/media only. Database backups/keys travel separately.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]
BLOCKED_PARTS = frozenset({'.git', '.venv', 'venv', '__pycache__', 'node_modules', 'instance', 'backups', 'source-materials'})
BLOCKED_SUFFIXES = ('.agekey', '.tar.gz.age', '.pem', '.sqlite3', '.db', '.dump', '.sql.gz', '.sql.bz2')


def git(root, *arguments):
    return subprocess.check_output(['git', '-C', str(root), *arguments], text=True).strip()


def allowed(name):
    path = Path(name)
    return not (set(path.parts) & BLOCKED_PARTS
                or path.name.startswith('.env') and path.name != '.env.example'
                or name.endswith(BLOCKED_SUFFIXES)
                or path.name.startswith('._') or path.name == '.DS_Store'
                or path.suffix == '.sql' and name != 'sql/20260405_story_certifications_add_chapter.sql')


def sha256_file(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def package(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    if output.is_relative_to(root):
        raise ValueError('Output must be outside the Git checkout')
    if git(root, 'status', '--porcelain'):
        raise ValueError('Commit/review changes first; refusing an ambiguous handoff')
    commit = git(root, 'rev-parse', 'HEAD')
    names = git(root, 'ls-files', '-z').split('\0')
    names = [name for name in names if name]
    if not all(allowed(name) for name in names):
        raise ValueError('Private/generated files tracked; review before packaging')
    output.mkdir(parents=True, exist_ok=True)
    archive = output / ('vicabc-source-' + commit[:12] + '.zip')
    receipt = archive.with_suffix('.json')
    partial = archive.with_suffix('.zip.partial')
    if any(path.exists() for path in (archive, receipt, partial)):
        raise FileExistsError('Refusing to overwrite a handoff package')
    metadata = {'format': 'vicabc-source-handoff-v1', 'git_commit': commit,
                'created_at_utc': datetime.now(timezone.utc).isoformat(),
                'includes_database_or_credentials': False, 'files': {}}
    try:
        subprocess.run(['git', '-C', str(root), 'archive', '--format=zip', '--prefix=vicabc/', '--output=' + str(partial), commit], check=True)
        with zipfile.ZipFile(partial, 'a', compression=zipfile.ZIP_DEFLATED) as bundle:
            for entry in bundle.infolist():
                if entry.is_dir():
                    continue
                name = entry.filename.removeprefix('vicabc/')
                if name not in names or not allowed(name):
                    raise ValueError('Unexpected archive member')
                digest = hashlib.sha256()
                with bundle.open(entry) as stream:
                    for block in iter(lambda: stream.read(1024 * 1024), b''):
                        digest.update(block)
                metadata['files'][name] = {'sha256': digest.hexdigest(), 'bytes': entry.file_size}
            if set(metadata['files']) != set(names):
                raise ValueError('Source archive is incomplete')
            bundle.writestr('vicabc/HANDOFF-MANIFEST.json', json.dumps(metadata, indent=2, ensure_ascii=False))
        partial.replace(archive)
        summary = {key: value for key, value in metadata.items() if key != 'files'}
        summary.update(archive=archive.name, sha256=sha256_file(archive), bytes=archive.stat().st_size, source_files=len(metadata['files']))
        receipt.write_text(json.dumps(summary, indent=2))
        return summary
    finally:
        partial.unlink(missing_ok=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('output', type=Path)
    print(json.dumps(package(ROOT, parser.parse_args().output), indent=2))
