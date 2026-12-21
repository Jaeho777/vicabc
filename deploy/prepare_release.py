"""Test a private git-archive staging tree and prepare guarded changed files.

Run with the production Python, as root, on the designated server.
This prepares a package only. It NEVER stops the service or writes to the DB.
"""

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import tarfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy.release_guard import RELEASE_ROOT_FILES, checksum, validate_retirements

PROJECT = Path('/var/www/voca_app')
ALLOWED = ('app', 'tests', 'deploy', 'docs', 'scripts')


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Usage: python deploy/prepare_release.py /opt/vicabc-staging/RELEASE')
    stage = Path(sys.argv[1]).resolve()
    if os.geteuid() != 0 or stage.parent != Path('/opt/vicabc-staging') or not PROJECT.is_dir():
        raise SystemExit('Use a private staging folder on the designated server.')
    if (stage / 'wsgi.py').read_bytes() != (PROJECT / 'wsgi.py').read_bytes():
        raise RuntimeError('Entrypoint changes need a separately reviewed deployment.')
    environment = {key: value for key, value in os.environ.items() if key not in (
        'DATABASE_URL', 'SQLALCHEMY_DATABASE_URI', 'VICABC_TEST_DATABASE_URI', 'SECRET_KEY',
    )}
    environment.update(VICABC_BOOTSTRAP_ON_START='0', PYTHONDONTWRITEBYTECODE='1')
    subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests'], cwd=stage, env=environment, check=True)
    subprocess.run([sys.executable, 'scripts/verify_media.py'], cwd=stage, env=environment, check=True)
    retired = validate_retirements(stage, PROJECT)
    files = [stage / name for name in RELEASE_ROOT_FILES]
    for top in ALLOWED:
        files.extend((stage / top).rglob('*'))
    expected = {}
    with tarfile.open(stage / 'release.tar.gz', 'w:gz') as bundle:
        for source in sorted(files):
            if source.is_symlink():
                raise RuntimeError('Staging tree must not contain symlinks.')
            if not source.is_file() or '__pycache__' in source.parts or source.suffix in {'.pyc', '.log'}:
                continue
            name = source.relative_to(stage).as_posix()
            destination = PROJECT / name
            previous = checksum(destination) if destination.is_file() else None
            if previous == checksum(source):
                continue
            expected[name] = previous
            bundle.add(source, arcname=name, recursive=False)
    if not expected:
        raise RuntimeError('No changed release files.')
    (stage / 'server-manifest.json').write_text(json.dumps(expected, indent=2))
    (stage / 'preflight.json').write_text(json.dumps({
        'format': 'vicabc-code-preflight-v1',
        'checked_at_utc': datetime.now(timezone.utc).isoformat(),
        'python': sys.version.split()[0],
        'python_tests_passed': True, 'media_passed': True,
        'candidate': {name: checksum(stage / name) for name in expected},
        'retired': retired,
    }, indent=2))
    print(json.dumps({'stage': str(stage), 'changed_files': len(expected), 'retired_files': len(retired), 'production_changed': False}))


if __name__ == '__main__':
    main()
