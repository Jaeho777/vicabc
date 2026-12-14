"""Create a private, online handoff backup on the existing server only.

Does not stop/restart the service or restore a database. DB and filesystem are
not one atomic snapshot: arrange a write freeze for a migration-quality copy.
Contains personal data and secrets. NEVER upload its output to GitHub.
"""

from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine
from deploy.release_school import backup_database, service_environment

PROJECT = Path('/var/www/voca_app')
BACKUPS = Path('/opt/vicabc-backups')
CONFIG_PATHS = (
    '/etc/vicabc/school-1030.env',
    '/etc/vicabc/backup.json',
    '/etc/apparmor.d/local/usr.sbin.mysqld',
    '/etc/systemd/system/vicabc-backup.service',
    '/etc/systemd/system/vicabc-backup.timer',
    '/etc/systemd/system/voca_app.service',
    '/etc/systemd/system/voca_app.service.d',
    '/etc/systemd/system/vicabc-promote-students.service',
    '/etc/systemd/system/vicabc-promote-students.timer',
    '/etc/nginx/sites-available/voca_app',
    '/etc/nginx/snippets/vicabc-notices.conf',
    '/etc/nginx/snippets/viclms.conf',
)


def digest(path):
    result = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            result.update(block)
    return result.hexdigest()


def main():
    if os.geteuid() != 0 or not PROJECT.is_dir() or not BACKUPS.is_dir():
        raise SystemExit('Run as root on the existing VICABC server only.')
    os.umask(0o077)
    engine = create_engine(service_environment())
    if engine.url.get_backend_name() != 'mysql' or engine.url.database != 'voca_app':
        raise SystemExit('Unexpected database; no backup was attempted.')
    day = datetime.now(ZoneInfo('Asia/Seoul')).strftime('%Y%m%d')
    folder = Path(tempfile.mkdtemp(prefix='handoff-' + day + '-', dir=BACKUPS))
    try:
        backup_database(engine, folder)
        subprocess.run([
            'tar', '--exclude=voca_app/venv', '--exclude=voca_app/.venv',
            '--exclude=voca_app/.git', '--exclude=__pycache__',
            '--exclude=*.log', '-czf', str(folder / 'project.tar.gz'),
            '-C', str(PROJECT.parent), PROJECT.name,
        ], check=True)
        configs = [p.lstrip('/') for p in CONFIG_PATHS if Path(p).exists()]
        subprocess.run(['tar', '-czf', str(folder / 'configuration.tar.gz'), '-C', '/', *configs], check=True)
        for name in ('project.tar.gz', 'configuration.tar.gz'):
            subprocess.run(['gzip', '-t', str(folder / name)], check=True)
        files = {p.name: {'bytes': p.stat().st_size, 'sha256': digest(p)} for p in folder.iterdir() if p.is_file()}
        result = {
            'created_at_utc': datetime.now(timezone.utc).isoformat(),
            'mode': 'online; DB and filesystem are not an atomic snapshot',
            'db': 'voca_app', 'files': files,
            'restore_tested': False, 'off_host_copy_verified': False,
        }
        (folder / 'manifest.json').write_text(json.dumps(result, indent=2))
        print(json.dumps({'backup': str(folder), 'files': len(files), 'checksums': 'manifest.json'}))
    finally:
        engine.dispose()


if __name__ == '__main__':
    main()
