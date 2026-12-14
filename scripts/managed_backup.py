"""Consistent, encrypted daily backup; operator-only, never a web endpoint.

Pre-copy while online, briefly stop web writes for DB+final file sync, restart,
then compress/encrypt the immutable snapshot. Only our own 7 daily archives
are rotated. Legacy backups and originals are never removed.
"""
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, text
from deploy.recovery import database_fingerprints, file_fingerprints, sha256
from deploy.release_school import PROJECT, backup_database, service_environment
from scripts.server_backup import CONFIG_PATHS

DESTINATION = Path('/opt/vicabc-backups/scheduled-v1')
CONFIG = Path('/etc/vicabc/backup.json')
STOP_MARKER = Path('/run/vicabc-backup.web-stopped')
RECOVERY_PYTHON = Path('/opt/vicabc-recovery-runtime/venv/bin/python')


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def resume_web():
    if STOP_MARKER.exists():
        run('systemctl', 'start', 'voca_app')
        STOP_MARKER.unlink()


def healthy_web():
    for attempt in range(20):
        try:
            with urllib.request.urlopen('http://127.0.0.1:5000/auth/login', timeout=3) as response:
                if response.status == 200:
                    return
        except OSError:
            pass
        time.sleep(0.5)
    raise RuntimeError('Web did not recover after backup write-freeze')


def sync_project(snapshot):
    target = snapshot / 'project/voca_app'
    target.mkdir(parents=True, exist_ok=True)
    run('rsync', '-a', '--delete', '--exclude=/venv/', '--exclude=/.venv/',
        '--exclude=/.git/', '--exclude=__pycache__/', '--exclude=*.log', '--exclude=._*',
        str(PROJECT) + '/', str(target) + '/')


def encrypt(archive, target, recipient):
    if target.exists():
        raise RuntimeError('Refusing to overwrite an existing encrypted archive')
    temporary = target.with_suffix(target.suffix + '.partial')
    try:
        with temporary.open('xb') as output:
            run('/usr/local/bin/age', '-r', recipient, str(archive), stdout=output)
            output.flush()
            os.fsync(output.fileno())
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def rotate():
    # Never glob the historical backup root, only our completed own-format files.
    archives = sorted(DESTINATION.glob('daily-v1-*.tar.gz.age'), reverse=True)
    for path in archives[7:]:
        if path.parent != DESTINATION or path.is_symlink():
            raise RuntimeError('Unsafe retention target')
        path.unlink()
        path.with_suffix(path.suffix + '.json').unlink(missing_ok=True)


def main():
    if os.geteuid() != 0 or not PROJECT.is_dir():
        raise SystemExit('Run as root on the designated server only.')
    if sys.argv[1:] == ['--resume-web']:
        resume_web()
        return
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(143))
    os.umask(0o077)
    if not RECOVERY_PYTHON.is_file():
        raise RuntimeError('Install the isolated recovery runtime before enabling backups')
    fixture = Path('/etc/vicabc/recovery-fixtures/sample.pptx')
    if not fixture.is_file():
        raise RuntimeError('PPT recovery fixture is required before enabling backups')
    configuration = json.loads(CONFIG.read_text())
    recipient = configuration['age_recipient']
    if not recipient.startswith('age1') or any(c.isspace() for c in recipient):
        raise ValueError('An age public recipient is required; never store a private key here')
    DESTINATION.mkdir(mode=0o700, parents=True, exist_ok=True)
    if DESTINATION.is_symlink() or shutil.disk_usage(DESTINATION).free < 16 * 1024 ** 3:
        raise RuntimeError('Unsafe backup destination or less than 16 GiB free')
    with Path('/run/lock/vicabc-maintenance.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        run('systemctl', 'is-active', '--quiet', 'voca_app')
        if subprocess.call(['systemctl', 'is-active', '--quiet', 'vicabc-promote-students.service']) == 0:
            raise RuntimeError('Promotion is running; retry the backup later')
        engine = create_engine(service_environment())
        if engine.url.get_backend_name() != 'mysql' or engine.url.database != 'voca_app':
            raise RuntimeError('Unexpected source database')
        work = Path(tempfile.mkdtemp(prefix='.snapshot-v1-', dir=DESTINATION))
        clear_archive = work.with_suffix('.tar.gz')
        stopped = False
        try:
            sync_project(work)
            freeze = time.monotonic()
            STOP_MARKER.write_text(str(os.getpid()))
            stopped = True
            run('systemctl', 'stop', 'voca_app')
            before = database_fingerprints(engine)
            with engine.connect() as connection:
                character_set, collation = connection.execute(text('SELECT @@character_set_database, @@collation_database')).one()
            backup_database(engine, work)
            sync_project(work)
            after = database_fingerprints(engine)
            if before != after:
                raise RuntimeError('Database changed during the write-freeze; refusing inconsistent backup')
            (work / 'database-fingerprints.json').write_text(json.dumps(before, indent=2))
            for item in CONFIG_PATHS:
                source = Path(item)
                if source.exists():
                    target = work / 'configuration' / source.relative_to('/')
                    target.parent.mkdir(parents=True, exist_ok=True)
                    if source.is_dir():
                        shutil.copytree(source, target)
                    else:
                        shutil.copy2(source, target)
            run('systemctl', 'start', 'voca_app')
            healthy_web()
            STOP_MARKER.unlink(missing_ok=True)
            stopped = False
            downtime = round(time.monotonic() - freeze, 3)
            materials = Path(configuration['source_materials'])
            if materials.is_dir() and materials.resolve().is_relative_to(Path('/opt/vicabc-backups')):
                shutil.copytree(materials, work / 'source-materials')
            else:
                raise RuntimeError('Original curriculum materials missing')
            runtime = work / 'runtime'
            model = runtime / 'cache/whisper/small.pt'
            model.parent.mkdir(parents=True)
            shutil.copy2('/root/.cache/whisper/small.pt', model)
            shutil.copy2(fixture, runtime / 'sample.pptx')
            frozen = subprocess.check_output([sys.executable, '-m', 'pip', 'freeze'], text=True)
            (runtime / 'requirements-production.txt').write_text(frozen)
            (runtime / 'versions.txt').write_text(sys.version + '\n')
            files = file_fingerprints(work)
            bundle = {
                'format': 'vicabc-recovery-v1', 'created_at_utc': datetime.now(timezone.utc).isoformat(),
                'database': 'voca_app', 'charset': character_set, 'collation': collation,
                'tables': before, 'files': files, 'web_write_freeze_seconds': downtime,
            }
            (work / 'bundle.json').write_text(json.dumps(bundle, indent=2))
            stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
            target = DESTINATION / ('daily-v1-' + stamp + '.tar.gz.age')
            run('tar', '-czf', str(clear_archive), '-C', str(work), '.')
            # Prove recoverability before accepting or rotating any backup.
            verification = run(str(RECOVERY_PYTHON), '-B', str(PROJECT / 'scripts/restore_drill.py'),
                               str(clear_archive), stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            proof = json.loads(verification.stdout.strip().splitlines()[-1])
            if not proof.get('success') or proof.get('archive_sha256') != sha256(clear_archive):
                raise RuntimeError('Daily restore verification failed')
            encrypt(clear_archive, target, recipient)
            result = {
                'archive': target.name, 'sha256': sha256(target), 'bytes': target.stat().st_size,
                'created_at_utc': bundle['created_at_utc'], 'format': bundle['format'],
                'tables': len(before), 'files': len(files), 'web_write_freeze_seconds': downtime,
                'off_host_copy_verified': False, 'restore_tested': True, 'restore': proof,
            }
            target.with_suffix(target.suffix + '.json').write_text(json.dumps(result, indent=2))
            state = DESTINATION / 'last-success.json'
            partial = DESTINATION / 'last-success.json.partial'
            partial.write_text(json.dumps(result, indent=2))
            partial.replace(state)
            rotate()
            print(json.dumps(result))
        finally:
            if stopped:
                resume_web()
            engine.dispose()
            clear_archive.unlink(missing_ok=True)
            # Exact directory created by this run, never the backup root.
            if work.parent == DESTINATION and work.name.startswith('.snapshot-v1-'):
                shutil.rmtree(work)


if __name__ == '__main__':
    main()
