"""Shared recovery checks. No app startup and no production writes."""
import hashlib
import json
from pathlib import Path
import tarfile

from sqlalchemy import inspect, text


def sha256(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def database_fingerprints(engine):
    result = {}
    with engine.connect() as connection:
        connection.execute(text('SET TRANSACTION READ ONLY'))
        inspector = inspect(connection)
        quote = engine.dialect.identifier_preparer.quote
        for name in sorted(inspector.get_table_names()):
            columns = inspector.get_pk_constraint(name)['constrained_columns']
            order = ' ORDER BY ' + ','.join(quote(c) for c in columns) if columns else ''
            rows = connection.execute(text('SELECT * FROM ' + quote(name) + order))
            encoded = [json.dumps(list(row), default=str, ensure_ascii=False).encode() + b'\n' for row in rows]
            if not columns:
                encoded.sort()
            value = hashlib.sha256()
            for row in encoded:
                value.update(row)
            result[name] = {'count': len(encoded), 'sha256': value.hexdigest()}
        connection.rollback()
    return result


def file_fingerprints(folder):
    return {
        path.relative_to(folder).as_posix(): {'sha256': sha256(path), 'bytes': path.stat().st_size}
        for path in sorted(folder.rglob('*')) if path.is_file()
    }


def safe_extract(archive, destination):
    """Only regular files/directories, never links, devices or escaping names."""
    destination = destination.resolve()
    with tarfile.open(archive, 'r:gz') as bundle:
        for member in bundle:
            name = Path(member.name)
            target = destination / name
            if (
                name.is_absolute() or '..' in name.parts
                or not (member.isfile() or member.isdir())
                or not target.resolve().is_relative_to(destination)
            ):
                raise ValueError('Unsafe backup archive member')
            if member.isdir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with bundle.extractfile(member) as source, target.open('xb') as output:
                for block in iter(lambda: source.read(1024 * 1024), b''):
                    output.write(block)
            target.chmod(member.mode & 0o777 & ~0o022)
