"""Read-only, redacted status report on the existing server; no student values.

Run as server root: venv/bin/python scripts/runtime_status.py [--schema]
Does not import/create the Flask app, change configuration, or call a cloud API.
"""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import shutil
import subprocess

from sqlalchemy import create_engine, inspect, text

SERVICE = 'voca_app.service'


def unit_properties(unit, properties):
    arguments = ['systemctl', 'show', unit]
    for item in properties:
        arguments.extend(['-p', item])
    output = subprocess.check_output(arguments, text=True)
    return dict(line.split('=', 1) for line in output.splitlines() if '=' in line)


def status(include_schema=False):
    app = unit_properties(SERVICE, ['ActiveState', 'MainPID', 'User', 'Group'])
    pid = app.pop('MainPID')
    if not pid.isdigit() or pid == '0':
        raise RuntimeError('Application is not running; inspect systemctl status first')
    environment = dict(pair.split(b'=', 1) for pair in Path(f'/proc/{pid}/environ').read_bytes().split(b'\0') if b'=' in pair)
    uri = environment.get(b'DATABASE_URL') or environment.get(b'SQLALCHEMY_DATABASE_URI')
    if not uri:
        raise RuntimeError('No explicit database URL in running service')
    engine = create_engine(uri.decode())
    if engine.url.get_backend_name() != 'mysql' or engine.url.database != 'voca_app':
        engine.dispose()
        raise RuntimeError('Unexpected database; refusing inspection')
    result = {
        'checked_at_utc': datetime.now(timezone.utc).isoformat(),
        'python': platform.python_version(), 'application': app,
        'disk_free_gib': round(shutil.disk_usage('/').free / 1024 ** 3, 1),
        'bootstrap_disabled': environment.get(b'VICABC_BOOTSTRAP_ON_START') == b'0',
        'secure_cookies': environment.get(b'SESSION_COOKIE_SECURE') == b'1',
        'database_user_is_root': engine.url.username == 'root',
        'units': {},
    }
    try:
        with engine.connect() as connection:
            connection.execute(text('SET TRANSACTION READ ONLY'))
            inspector = inspect(connection)
            quote = engine.dialect.identifier_preparer.quote
            result['mysql_version'] = connection.execute(text('SELECT VERSION()')).scalar_one()
            tables = sorted(inspector.get_table_names())
            result['table_counts'] = {name: connection.execute(text('SELECT COUNT(*) FROM ' + quote(name))).scalar_one() for name in tables}
            if include_schema:
                result['schema'] = {name: {
                    'columns': [{'name': column['name'], 'type': str(column['type']), 'nullable': column['nullable']} for column in inspector.get_columns(name)],
                    'primary_key': inspector.get_pk_constraint(name)['constrained_columns'],
                    'foreign_keys': inspector.get_foreign_keys(name),
                    'unique_constraints': inspector.get_unique_constraints(name),
                    'indexes': inspector.get_indexes(name),
                } for name in tables}
            connection.rollback()
    finally:
        engine.dispose()
    for unit in ('nginx', 'mysql', 'vicabc-backup.timer', 'vicabc-backup.service', 'vicabc-promote-students.timer', 'vicabc-promote-students.service', 'certbot.timer'):
        result['units'][unit] = unit_properties(unit, ['ActiveState', 'Result', 'ExecMainStatus'])
    latest = Path('/opt/vicabc-backups/scheduled-v1/last-success.json')
    if latest.is_file():
        result['last_backup'] = json.loads(latest.read_text())
    return result


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--schema', action='store_true', help='Include column/index metadata, never table rows')
    options = parser.parse_args()
    print(json.dumps(status(options.schema), indent=2, ensure_ascii=False))
