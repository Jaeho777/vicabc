"""Restore a DECRYPTED recovery bundle to a private, socket-only MySQL instance.

Never connects to, drops or restores the production DB. Reports contain counts
and checks, not student records or passwords. The private clone is removed only
after success; failed drills retain private diagnostics for the operator.
"""
import argparse
import grp
import json
import os
from pathlib import Path
import pwd
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from deploy.recovery import database_fingerprints, safe_extract, sha256

BASE = Path('/opt/vicabc-restore-drills')


def mysql(socket, sql=None, source=None, log=None):
    # No defaults, TCP or inherited MYSQL_PWD. This exact private socket only.
    environment = {k: v for k, v in os.environ.items() if not k.startswith('MYSQL')}
    arguments = ['/usr/bin/mysql', '--no-defaults', '--protocol=SOCKET', '--socket=' + str(socket), '-u', 'root']
    if source:
        arguments += ['voca_app']
    with source.open('rb') if source else open(os.devnull, 'rb') as stream:
        subprocess.run(arguments, input=sql.encode() if sql else None,
                       stdin=stream if not sql else None, stdout=log, stderr=log,
                       env=environment, check=True)


def web_checks(project, uri):
    for key in ('DATABASE_URL', 'SQLALCHEMY_DATABASE_URI', 'SECRET_KEY', 'VICABC_TEST_DATABASE_URI'):
        os.environ.pop(key, None)
    sys.path.insert(0, str(project))
    import app as restored_module
    if not Path(restored_module.__file__).resolve().is_relative_to(project.resolve()):
        raise RuntimeError('Refusing to test the production application path')
    application = restored_module.create_app({
        'TESTING': True, 'SECRET_KEY': secrets.token_hex(32),
        'SQLALCHEMY_DATABASE_URI': uri, 'BOOTSTRAP_ON_START': False,
        'SESSION_COOKIE_SECURE': False,
        'NOTICE_UPLOAD_DIR': str(project / 'instance/notice-attachments'),
        'NOTICE_PREVIEW_DIR': str(project / 'instance/notice-previews'),
    })
    from app.models.user import User
    from app.models.school import AccountSecurity, Membership
    from app.extensions import db
    from flask import g
    result = {}
    with application.app_context():
        client = application.test_client()
        if client.get('/auth/login').status_code != 200 or client.get('/school/').status_code != 302:
            raise RuntimeError('Restored anonymous access checks failed')
        result['anonymous'] = True
        admin = User.query.filter_by(is_admin=True, admin_type='A').first()
        if not admin:
            raise RuntimeError('No restored administrator')
        def member_user(role):
            member = Membership.query.filter_by(role=role, active=True).first()
            return member.user_id if member else None

        for label, account_id, expected in (
            ('admin', admin.id, 200),
            ('master', member_user('master'), 200),
            ('student', member_user('student'), 403),
        ):
            if account_id is None:
                result[label] = 'no existing account in snapshot'
                continue
            # The outer app context is deliberately shared for DB inspection;
            # clear Flask-Login's request cache before switching test identities.
            g.pop('_login_user', None)
            with client.session_transaction() as session:
                session.clear()
                session['_user_id'], session['_fresh'] = str(account_id), True
                security = db.session.get(AccountSecurity, account_id)
                if security:
                    session['auth_version'] = security.session_version
            for path in ('/', '/auth/profile', '/notices', '/voca/', '/village/'):
                if client.get(path).status_code != 200:
                    raise RuntimeError('Restored role route failed: ' + label + ' ' + path)
            if client.get('/school/').status_code != expected:
                raise RuntimeError('Restored management authorization failed: ' + label)
            result[label] = True
        # Exercise the real password form without knowing/resetting a real user's
        # password. This synthetic account exists only in the disposable clone.
        password = secrets.token_urlsafe(24)
        fixture = User(username='recovery-login-' + secrets.token_hex(6), full_name='복구 로그인 시험',
                       gender='미입력', age=0, church='복구 시험', grade=1, parent_phone='',
                       security_question='격리 시험', security_answer='사용 안 함')
        fixture.set_password(password)
        db.session.add(fixture)
        db.session.commit()
        username = fixture.username
        g.pop('_login_user', None)
        client = application.test_client()
        html = client.get('/auth/login').get_data(as_text=True)
        token = re.search(r'name="csrf_token"[^>]*value="([^"]+)"', html)
        if not token:
            raise RuntimeError('Restored login form has no CSRF token')
        response = client.post('/auth/login', data={'username': username, 'password': password, 'csrf_token': token[1]})
        if response.status_code != 302 or client.get('/auth/profile').status_code != 200:
            raise RuntimeError('Restored password login failed')
        result['password_login_fixture'] = True
    return result, application


def feature_checks(application, project, runtime):
    """Exercise restored model/media and isolated slide conversion, not mocks."""
    os.environ['XDG_CACHE_HOME'] = str(runtime / 'cache')
    import torch
    import whisper
    from app.services.speech_service import transcribe_audio
    torch.set_num_threads(2)
    model = runtime / 'cache/whisper/small.pt'
    expected_model = whisper._MODELS['small'].split('/')[-2]
    if not model.is_file() or sha256(model) != expected_model:
        raise RuntimeError('Verified restored Whisper model is missing; refusing download fallback')
    # A full, fixed sentence is an intelligibility smoke fixture. An isolated
    # "school" can be transcribed as "it's cool" even in the original audio;
    # ASR is not a phonetic correctness assessment of single words.
    # Fixed historical sentence fixture; current VOCA preview is a single word.
    pronunciation = project / 'app/static/audio/voca/kokoro-heart-v1/d109e565bb7874778a876af3.mp3'
    if sha256(pronunciation) != '03bc05384e109a906b37ea540917155f29793950c1ea71c505e96f743b0e5051':
        raise RuntimeError('Speech recovery fixture changed')
    transcript = transcribe_audio(str(pronunciation))['text']
    if re.sub(r'[^a-z]', '', transcript.casefold()) != 'helloletslearnenglishtogether':
        raise RuntimeError('Restored speech recognition smoke test failed')
    result = {'speech_preview_sentence_recognized': True, 'restored_model_sha256': expected_model, 'torch': torch.__version__}
    fixture = runtime / 'sample.pptx'
    if fixture.is_file():
        from werkzeug.datastructures import FileStorage
        from app.models.notice import Notice
        from app.services.notice_attachments import save_notice
        from app.services.notice_preview import prepare_preview, preview_page_path
        with application.app_context():
            renderer = Path(application.config['NOTICE_PREVIEW_RENDERER'])
            if sha256(renderer) != sha256(project / 'scripts/render_notice_preview.py'):
                raise RuntimeError('Installed PPT worker differs from restored source')
            notice = Notice(title='격리 복구 시험', body='운영 DB에는 생성하지 않음')
            with fixture.open('rb') as stream:
                save_notice(notice, FileStorage(stream=stream, filename='recovery-sample.pptx'))
            # Replay the deployed web service's default 0022 umask for legacy
            # snapshots too. New code explicitly fixes the worker traversal
            # mode; archives themselves and DB work remain private (0077).
            previous_mask = os.umask(0o022)
            try:
                status = prepare_preview(notice.attachment)
            finally:
                os.umask(previous_mask)
            if status['state'] != 'ready' or status['pages'] < 1:
                raise RuntimeError('Restored PPT conversion smoke test failed')
            for page in range(1, status['pages'] + 1):
                if not preview_page_path(notice.attachment, page).is_file():
                    raise RuntimeError('Restored slide page missing')
            result['ppt_pages_rendered'] = status['pages']
    else:
        raise RuntimeError('PPT recovery fixture is missing; refusing an incomplete verification')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('archive', type=Path)
    args = parser.parse_args()
    if os.geteuid() != 0 or not args.archive.is_file():
        raise SystemExit('Run as root with a decrypted private bundle.')
    os.umask(0o077)
    sys.dont_write_bytecode = True
    BASE.mkdir(parents=True, mode=0o710, exist_ok=True)
    mysql_user, mysql_group = pwd.getpwnam('mysql'), grp.getgrnam('mysql')
    os.chown(BASE, 0, mysql_group.gr_gid)
    BASE.chmod(0o710)
    work = Path(tempfile.mkdtemp(prefix='drill-', dir=BASE))
    os.chown(work, 0, mysql_group.gr_gid)
    work.chmod(0o750)
    snapshot = work / 'snapshot'
    snapshot.mkdir(mode=0o700)
    process, engine, succeeded = None, None, False
    started = time.monotonic()
    report = {'archive_sha256': sha256(args.archive), 'production_restored': False}
    try:
        safe_extract(args.archive, snapshot)
        bundle = json.loads((snapshot / 'bundle.json').read_text())
        if bundle.get('format') != 'vicabc-recovery-v1' or bundle.get('database') != 'voca_app':
            raise RuntimeError('Unexpected recovery package')
        for name, entry in bundle['files'].items():
            path = snapshot / name
            if not path.resolve().is_relative_to(snapshot.resolve()) or sha256(path) != entry['sha256']:
                raise RuntimeError('Restored file integrity mismatch')
        actual_files = {p.relative_to(snapshot).as_posix() for p in snapshot.rglob('*') if p.is_file()}
        if actual_files != set(bundle['files']) | {'bundle.json'}:
            raise RuntimeError('Unexpected or missing files in bundle')
        report['files_verified'] = len(bundle['files'])
        data, runtime = work / 'mysql-data', work / 'mysql-run'
        for folder in (data, runtime):
            folder.mkdir(mode=0o700)
            os.chown(folder, mysql_user.pw_uid, mysql_group.gr_gid)
        socket = runtime / 'mysql.sock'
        with (work / 'mysql-private.log').open('wb') as log:
            subprocess.run(['/usr/sbin/mysqld', '--no-defaults', '--initialize-insecure', '--user=mysql',
                            '--datadir=' + str(data), '--skip-log-bin', '--mysqlx=OFF'], stdout=log, stderr=log, check=True)
            process = subprocess.Popen([
                '/usr/sbin/mysqld', '--no-defaults', '--user=mysql', '--datadir=' + str(data),
                '--socket=' + str(socket), '--pid-file=' + str(runtime / 'mysql.pid'),
                '--log-error=' + str(runtime / 'mysql.log'), '--skip-networking=ON', '--mysqlx=OFF',
                '--skip-log-bin', '--secure-file-priv=NULL', '--local-infile=OFF', '--innodb-buffer-pool-size=64M',
            ], stdout=log, stderr=log)
            for attempt in range(180):
                if socket.exists():
                    break
                if process.poll() is not None:
                    raise RuntimeError('Private MySQL did not start')
                time.sleep(0.5)
            else:
                raise RuntimeError('Private MySQL startup timed out')
            uri = URL.create('mysql+pymysql', username='root', database='mysql', query={'unix_socket': str(socket)})
            engine = create_engine(uri)
            with engine.connect() as connection:
                actual_socket, actual_data, networking = connection.execute(text('SELECT @@socket, @@datadir, @@skip_networking')).one()
            if Path(actual_socket) != socket or Path(actual_data).resolve() != data.resolve() or not networking:
                raise RuntimeError('Refusing a non-isolated MySQL instance')
            charset, collation = bundle['charset'], bundle['collation']
            if not re.fullmatch(r'utf8mb4', charset) or not re.fullmatch(r'utf8mb4_[a-z0-9_]+', collation):
                raise ValueError('Unexpected charset/collation')
            mysql(socket, sql=f'CREATE DATABASE voca_app CHARACTER SET {charset} COLLATE {collation};', log=log)
            mysql(socket, source=snapshot / 'database.sql', log=log)
        engine.dispose()
        uri = uri.set(database='voca_app')
        engine = create_engine(uri)
        if database_fingerprints(engine) != bundle['tables']:
            raise RuntimeError('Restored database rows differ from the frozen source snapshot')
        report.update(tables_verified=len(bundle['tables']), users_restored=bundle['tables']['users']['count'],
                      all_table_fingerprints_equal=True, authentication_hashes_preserved=True, socket_only=True)
        project = snapshot / 'project/voca_app'
        report['web'], application = web_checks(project, uri.render_as_string(hide_password=False))
        report['features'] = feature_checks(application, project, snapshot / 'runtime')
        subprocess.run([sys.executable, '-B', str(project / 'scripts/verify_media.py')], cwd=project, check=True)
        report.update(success=True, seconds=round(time.monotonic() - started, 2))
        succeeded = True
    except BaseException:
        (work / 'error-private.txt').write_text(traceback.format_exc())
        report.update(success=False, diagnostic_directory=str(work))
    finally:
        if engine:
            engine.dispose()
        if process and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=30)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
        reports = BASE / 'reports'
        reports.mkdir(mode=0o700, exist_ok=True)
        (reports / (work.name + '.json')).write_text(json.dumps(report, indent=2))
        if succeeded and work.parent == BASE and work.name.startswith('drill-'):
            shutil.rmtree(work)
    print(json.dumps(report))
    return 0 if succeeded else 1


if __name__ == '__main__':
    raise SystemExit(main())
