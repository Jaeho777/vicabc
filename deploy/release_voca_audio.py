"""Guarded VOCA-only release: back up files, restart, verify; never open a DB.

Usage (server root): venv/bin/python STAGE/deploy/release_voca_audio.py STAGE
STAGE must first pass deploy/prepare_release.py. Retains newly added immutable
assets on rollback, but restores every overwritten file. No cloud API calls.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.request

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from deploy.release_school import validate_release

PROJECT = Path('/var/www/voca_app')
SERVICE = 'voca_app.service'
RUNTIME_FILES = {
    'app/data/voca_audio.json',
    'app/data/archive/voca_audio_recorded_20261214.json',
    'app/services/voca_audio.py', 'app/school_setup.py',
    'app/static/js/speech-player.js',
    'app/templates/shared/speech_controls.html',
    'app/templates/voca/practice_word.html',
    'app/templates/voca_exam/exam_word.html',
    'app/static/audio/voca/google-neural2-preview-20261215-v1/index.html',
}


def allowed_file(name):
    return (name in RUNTIME_FILES or name == 'README.md'
            or name.startswith(('docs/', 'tests/', 'scripts/', 'deploy/',
                                'app/static/audio/voca/google-neural2-v1/')))


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def wait_for_login():
    for attempt in range(30):
        try:
            with urllib.request.urlopen('http://127.0.0.1:5000/auth/login', timeout=2) as response:
                if response.status == 200:
                    return
        except Exception:
            pass
        time.sleep(1)
    raise RuntimeError('Login page failed after release')


def install_file(source, target):
    directory = target.parent
    missing = []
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
        temporary.chmod(0o644)
        temporary.replace(target)
    finally:
        temporary.unlink(missing_ok=True)


def release(stage):
    files = validate_release(stage)
    if not all(allowed_file(name) for name in files):
        raise ValueError('Non-VOCA runtime change requires a different deployment plan')
    candidate = json.loads((stage / 'app/data/voca_audio.json').read_text())
    if candidate.get('voice') != 'en-US-Neural2-F' or len(candidate.get('words', {})) != 800:
        raise ValueError('Unexpected release manifest')
    folder = Path(tempfile.mkdtemp(prefix='voca-google-20261215-', dir='/opt/vicabc-backups'))
    folder.chmod(0o700)
    before = {}
    for name in files:
        source = PROJECT / name
        before[name] = digest(source) if source.is_file() else None
        if source.is_file():
            target = folder / 'files' / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    (folder / 'files-before.json').write_text(json.dumps(before, indent=2))
    stopped = False
    try:
        # Validate once more after backup, before stopping or overwriting.
        validate_release(stage)
        subprocess.run(['systemctl', 'stop', SERVICE], check=True)
        stopped = True
        for name in files:
            install_file(stage / name, PROJECT / name)
        subprocess.run([str(PROJECT / 'venv/bin/python'), 'scripts/verify_media.py'], cwd=PROJECT, check=True)
        subprocess.run(['systemctl', 'start', SERVICE], check=True)
        wait_for_login()
        result = {'backup': str(folder), 'files': len(files),
                  'manifest_sha256': digest(PROJECT / 'app/data/voca_audio.json'),
                  'database_accessed_by_deployer': False, 'configuration_changes': False,
                  'status': 'deployed'}
        (folder / 'result.json').write_text(json.dumps(result, indent=2))
        print(json.dumps(result))
    except Exception:
        if stopped:
            for name, previous in before.items():
                if previous is not None:
                    install_file(folder / 'files' / name, PROJECT / name)
            subprocess.run(['systemctl', 'restart', SERVICE], check=False)
        (folder / 'result.json').write_text(json.dumps({'status': 'rolled-back',
             'note': 'Previously existing files restored; unreferenced new assets retained.'}))
        raise


def main():
    if len(sys.argv) != 2:
        raise SystemExit('Provide the tested private staging directory')
    stage = Path(sys.argv[1]).resolve()
    if os.geteuid() != 0 or stage.parent != Path('/opt/vicabc-staging') or not PROJECT.is_dir():
        raise SystemExit('Run as root in private staging on the existing server only')
    os.umask(0o077)
    with Path('/run/lock/vicabc-maintenance.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        release(stage)


if __name__ == '__main__':
    main()
