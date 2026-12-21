"""Code-only deployment/rollback for the existing server. Dry run by default.

Never imports the app, reads database credentials, runs DDL or installs packages.
Schema/startup/dependency changes require a separate migration plan.
"""
import argparse
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy.release_guard import PROJECT, checksum, safe_path, validate_release, validate_retirements

SERVICE = 'voca_app.service'
BACKUPS = Path('/opt/vicabc-backups')
STAGING = Path('/opt/vicabc-staging')
SCHEMA_FILES = frozenset({'app/config.py', 'app/extensions.py', 'app/__init__.py', 'app/school_setup.py'})


def code_only(name):
    return name not in SCHEMA_FILES and not name.startswith('app/models/')


def preflight(stage, project=PROJECT):
    files = validate_release(stage, project)
    retired = validate_retirements(stage, project)
    if any(not code_only(name) for name in [*files, *retired]):
        raise RuntimeError('Startup/schema/config changes require a separate migration plan')
    proof = json.loads((stage / 'preflight.json').read_text())
    expected = {name: checksum(stage / name) for name in files}
    if (proof.get('format') != 'vicabc-code-preflight-v1'
            or proof.get('python_tests_passed') is not True
            or proof.get('media_passed') is not True or proof.get('candidate') != expected
            or proof.get('retired', {}) != retired):
        raise RuntimeError('Run prepare_release.py on this exact candidate first')
    return [*files, *retired]


def install_file(source, target, mode):
    """Atomic file replacement; new static directories remain Nginx-readable."""
    missing, directory = [], target.parent
    while not directory.exists():
        missing.append(directory)
        directory = directory.parent
    for directory in reversed(missing):
        directory.mkdir(mode=0o755)
        directory.chmod(0o755)
    descriptor, name = tempfile.mkstemp(prefix='.' + target.name + '.', dir=target.parent)
    os.close(descriptor)
    temporary = Path(name)
    try:
        shutil.copyfile(source, temporary)
        temporary.chmod(mode)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def service(action):
    subprocess.run(['systemctl', action, SERVICE], check=True)


def healthy_web():
    for _ in range(30):
        try:
            with urllib.request.urlopen('http://127.0.0.1:5000/auth/login', timeout=2) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(1)
    raise RuntimeError('Login health check failed')


def require_bootstrap_disabled():
    pid = subprocess.check_output(['systemctl', 'show', SERVICE, '-p', 'MainPID', '--value'], text=True).strip()
    if not pid.isdigit() or pid == '0':
        raise RuntimeError('Application must be running before code deployment')
    # Inspect only a non-secret flag; never print/import the process environment.
    if b'VICABC_BOOTSTRAP_ON_START=0' not in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0'):
        raise RuntimeError('Disable startup DB bootstrap before code-only deployment')


def result_file(folder, status):
    (folder / 'result.json').write_text(json.dumps({
        'status': status, 'updated_at_utc': datetime.now(timezone.utc).isoformat(),
        'database_changed_by_deployer': False, 'configuration_changed': False,
    }, indent=2))


def backup_files(stage, project, files, backup_root):
    folder = Path(tempfile.mkdtemp(prefix='code-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ-'), dir=backup_root))
    folder.chmod(0o700)
    entries = {}
    for name in files:
        target = safe_path(project, name)
        previous = checksum(target) if target.is_file() else None
        mode = stat.S_IMODE(target.stat().st_mode) if previous is not None else 0o644
        after = checksum(stage / name) if (stage / name).is_file() else None
        entries[name] = {'before': previous, 'after': after, 'mode': mode}
        if previous is not None:
            saved = folder / 'files' / name
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(target, saved)
            saved.chmod(0o600)
    (folder / 'manifest.json').write_text(json.dumps({'format': 'vicabc-code-backup-v1', 'files': entries}, indent=2))
    result_file(folder, 'prepared')
    return folder, entries


def restore_files(folder, entries, project):
    for name, entry in entries.items():
        target = safe_path(project, name)
        if entry['before'] is None:
            target.unlink(missing_ok=True)
        else:
            install_file(folder / 'files' / name, target, entry['mode'])


def deploy(stage, project=PROJECT, backup_root=BACKUPS):
    files = preflight(stage, project)
    require_bootstrap_disabled()
    folder, entries = backup_files(stage, project, files, backup_root)
    # Catch drift during backup before stopping the application.
    preflight(stage, project)
    stopped = False
    try:
        service('stop')
        stopped = True
        for name in files:
            target = safe_path(project, name)
            if entries[name]['after'] is None:
                target.unlink()
            else:
                install_file(stage / name, target, entries[name]['mode'])
        subprocess.run([str(project / 'venv/bin/python'), 'scripts/verify_media.py'], cwd=project, check=True)
        service('start')
        healthy_web()
        result_file(folder, 'deployed')
    except Exception:
        if stopped:
            try:
                service('stop')
                restore_files(folder, entries, project)
                service('start')
                healthy_web()
                result_file(folder, 'rolled-back')
            except Exception:
                result_file(folder, 'rollback-failed')
                raise
        raise
    return folder


def rollback_preflight(folder, project=PROJECT):
    record = json.loads((folder / 'manifest.json').read_text())
    entries = record.get('files')
    if record.get('format') != 'vicabc-code-backup-v1' or not isinstance(entries, dict) or not entries:
        raise RuntimeError('Not a code-only backup')
    for name, entry in entries.items():
        target = safe_path(project, name)
        actual = checksum(target) if target.is_file() else None
        if (not code_only(name) or actual != entry['after']
                or (entry['after'] is None and target.exists())):
            raise RuntimeError('File changed after release; refusing rollback: ' + name)
        mode = entry.get('mode')
        if not isinstance(mode, int) or not 0 <= mode <= 0o777:
            raise RuntimeError('Invalid backup file mode')
        if entry['before'] is not None:
            saved = safe_path(folder / 'files', name)
            if not saved.is_file() or checksum(saved) != entry['before']:
                raise RuntimeError('Backup file integrity failure: ' + name)
    return entries


def rollback(folder, project=PROJECT):
    entries = rollback_preflight(folder, project)
    require_bootstrap_disabled()
    service('stop')
    try:
        restore_files(folder, entries, project)
    finally:
        service('start')
    healthy_web()
    result_file(folder, 'rolled-back')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('directory', type=Path, help='New staging path, or a code backup with --rollback')
    parser.add_argument('--apply', action='store_true', help='Actually stop/restart the service and replace code')
    parser.add_argument('--rollback', action='store_true', help='Restore code only; never restore a database')
    args = parser.parse_args()
    directory = args.directory.resolve()
    root = BACKUPS if args.rollback else STAGING
    if (os.geteuid() != 0 or directory.parent != root or not directory.is_dir()
            or directory.stat().st_mode & 0o077 or directory.stat().st_uid != 0
            or (args.rollback and not directory.name.startswith('code-'))):
        parser.error('Use a root-owned 0700 staging/code-backup directory on the designated server')
    os.umask(0o077)
    with Path('/run/lock/vicabc-maintenance.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        files = rollback_preflight(directory) if args.rollback else preflight(directory)
        if not args.apply:
            removed = [] if args.rollback else sorted(validate_retirements(directory))
            print(json.dumps({'dry_run': True, 'files': sorted(files), 'retired_files': removed, 'database_changed': False}))
            return
        if args.rollback:
            rollback(directory)
            print(json.dumps({'status': 'rolled-back', 'backup': str(directory)}))
        else:
            backup = deploy(directory)
            print(json.dumps({'status': 'deployed', 'backup': str(backup), 'files': len(files)}))


if __name__ == '__main__':
    main()
