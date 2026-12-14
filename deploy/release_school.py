"""Run on the existing server as root after isolated tests pass.

Usage: venv/bin/python deploy/release_school.py /opt/vicabc-staging/RELEASE
Requires release.tar.gz + server-manifest.json in that private staging folder.
Backs up before changing files. Rollback restores code/config, never an old DB.
No passwords, account names or student records are printed.
"""

import hashlib
import fcntl
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

from sqlalchemy import create_engine, inspect, text

PROJECT = Path("/var/www/voca_app")
ENVIRONMENT = Path("/etc/vicabc/school-1030.env")
PYTHON = PROJECT / "venv/bin/python"
SERVICE = "voca_app.service"
UNITS = ("vicabc-promote-students.service", "vicabc-promote-students.timer")


def run(*args, **kwargs):
    return subprocess.run(args, check=True, **kwargs)


def service_environment():
    pid = subprocess.check_output(
        ["systemctl", "show", SERVICE, "-p", "MainPID", "--value"], text=True
    ).strip()
    for pair in Path(f"/proc/{pid}/environ").read_bytes().split(b"\0"):
        if b"=" in pair:
            key, value = pair.split(b"=", 1)
            os.environ[key.decode()] = value.decode()
    return runpy.run_path(str(PROJECT / "app/config.py"))["Config"].SQLALCHEMY_DATABASE_URI


def fingerprints(engine):
    result = {}
    with engine.connect() as connection:
        for name in sorted(inspect(engine).get_table_names()):
            # DB names originate from the inspector, not a request.
            quote = engine.dialect.identifier_preparer.quote
            columns = inspect(engine).get_pk_constraint(name)["constrained_columns"]
            order = " ORDER BY " + ",".join(quote(c) for c in columns) if columns else ""
            rows = connection.execute(text("SELECT * FROM " + quote(name) + order))
            digest, count = hashlib.sha256(), 0
            for row in rows:
                digest.update(json.dumps(list(row), default=str, ensure_ascii=False).encode())
                digest.update(b"\n")
                count += 1
            result[name] = {"count": count, "sha256": digest.hexdigest()}
    return result


def backup_database(engine, folder):
    url = engine.url
    # Use a root-only option file; the password never appears in process args.
    def quoted(value):
        return '"' + str(value or "").replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'

    credentials = folder / "mysql-client.cnf"
    credentials.write_text(
        "[client]\nuser=" + quoted(url.username) + "\npassword=" + quoted(url.password)
        + "\nhost=" + quoted(url.host or "localhost") + "\nport=" + str(url.port or 3306) + "\n"
    )
    credentials.chmod(0o600)
    try:
        with (folder / "database.sql").open("wb") as output:
            run(
                "mysqldump", "--defaults-extra-file=" + str(credentials),
                "--single-transaction", "--no-tablespaces", "--routines", "--triggers",
                "--events", "--hex-blob", url.database, stdout=output,
            )
        (folder / "database.sql").chmod(0o600)
    finally:
        credentials.unlink(missing_ok=True)


def install_environment(uri):
    replacements = {"DATABASE_URL": uri, "VICABC_BOOTSTRAP_ON_START": "0"}
    lines = [
        line for line in ENVIRONMENT.read_text().splitlines()
        if line.split("=", 1)[0] not in replacements
    ]
    lines += [key + "=" + json.dumps(value) for key, value in replacements.items()]
    ENVIRONMENT.write_text("\n".join(lines) + "\n")
    ENVIRONMENT.chmod(0o600)
    return dict(os.environ, **replacements, VICABC_MAINTENANCE_ONLY="1")


def validate_release(stage, project=PROJECT):
    """Fail closed on missing manifest guards, drift or a substituted payload."""
    stage, project = stage.resolve(), project.resolve()
    expected = json.loads((stage / "server-manifest.json").read_text())
    with tarfile.open(stage / "release.tar.gz") as bundle:
        entries = bundle.getmembers()
        files = [entry.name for entry in entries]
        if (
            not isinstance(expected, dict) or not files
            or len(files) != len(set(files)) or set(files) != set(expected)
            or any(not entry.isfile() for entry in entries)
        ):
            raise RuntimeError("Release requires one manifest guard per regular file")
        payload = {}
        for entry in entries:
            with bundle.extractfile(entry) as stream:
                payload[entry.name] = hashlib.sha256(stream.read()).hexdigest()
    for name in files:
        path = Path(name)
        if (
            path.is_absolute() or ".." in path.parts or not (stage / path).is_file()
            or (name != "README.md" and path.parts[0] not in ("app", "tests", "deploy", "docs", "scripts"))
            or not (project / path).resolve().is_relative_to(project.resolve())
            or not (stage / path).resolve().is_relative_to(stage)
        ):
            raise RuntimeError("Invalid release file")
        if hashlib.sha256((stage / path).read_bytes()).hexdigest() != payload[name]:
            raise RuntimeError("Staged file differs from archive: " + name)
        previous = expected[name]
        if previous is not None and (not isinstance(previous, str) or not re.fullmatch(r"[0-9a-f]{64}", previous)):
            raise RuntimeError("Invalid preflight checksum")
        target = project / path
        actual = hashlib.sha256(target.read_bytes()).hexdigest() if target.is_file() else None
        if actual != previous or (previous is None and target.exists()):
            raise RuntimeError("Production changed since preflight: " + name)
    return files


def release_main():
    stage = Path(sys.argv[1]).resolve()
    if os.geteuid() != 0 or stage.parent != Path("/opt/vicabc-staging"):
        raise RuntimeError("Use a private staging directory on the designated server.")
    files = validate_release(stage)

    uri = service_environment()
    engine = create_engine(uri)
    if engine.url.get_backend_name() != "mysql" or engine.url.database != "voca_app":
        raise RuntimeError("Unexpected production database")
    folder = Path(tempfile.mkdtemp(prefix=stage.name + "-", dir="/opt/vicabc-backups"))
    shutil.copy2(ENVIRONMENT, folder / "environment.before")
    existed = []
    for name in files:
        source = PROJECT / name
        if source.exists():
            destination = folder / "files" / name
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
            existed.append(name)
    for unit in UNITS:
        path = Path("/etc/systemd/system") / unit
        if path.exists():
            shutil.copy2(path, folder / unit)
    (folder / "release-files.json").write_text(json.dumps({"files": files, "existed": existed}))
    timer_was_enabled = subprocess.call(
        ["systemctl", "is-enabled", "--quiet", UNITS[1]]
    ) == 0
    timer_was_active = subprocess.call(
        ["systemctl", "is-active", "--quiet", UNITS[1]]
    ) == 0
    stopped, units_changed = False, False
    try:
        run("systemctl", "stop", SERVICE)
        stopped = True
        before = fingerprints(engine)
        (folder / "before.json").write_text(json.dumps(before, indent=2))
        backup_database(engine, folder)
        for name in files:
            target = PROJECT / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(stage / name, target)
            target.chmod(stat.S_IMODE(target.stat().st_mode) | 0o444)
        environment = install_environment(uri)
        with (folder / "migration.log").open("w") as log:
            run(str(PYTHON), "-m", "flask", "--app", "wsgi", "init-school",
                cwd=PROJECT, env=environment, stdout=log, stderr=log)
            run(str(PYTHON), "-m", "flask", "--app", "wsgi", "promote-students", "--dry-run",
                cwd=PROJECT, env=environment, stdout=log, stderr=log)
        after = fingerprints(engine)
        changed = [name for name, value in before.items() if after.get(name) != value]
        if changed:
            raise RuntimeError("Existing table changed during migration: " + ", ".join(changed))
        (folder / "after.json").write_text(json.dumps(after, indent=2))
        run("systemctl", "start", SERVICE)
        import time

        for attempt in range(20):
            try:
                with urllib.request.urlopen("http://127.0.0.1:5000/auth/login", timeout=3) as response:
                    if response.status == 200:
                        break
            except Exception:
                if attempt == 19:
                    raise
                time.sleep(1)
        units_changed = True
        for unit in UNITS:
            shutil.copy2(stage / "deploy" / unit, Path("/etc/systemd/system") / unit)
        run("systemctl", "daemon-reload")
        run("systemctl", "start", UNITS[0])
        run("systemctl", "enable", "--now", UNITS[1])
        run("systemctl", "is-active", SERVICE)
        run("systemctl", "is-active", UNITS[1])
        result = {"backup": str(folder), "files": len(files), "legacy_tables_unchanged": len(before)}
        (folder / "result.json").write_text(json.dumps(result, indent=2))
        print(json.dumps(result))
    except Exception:
        if units_changed:
            subprocess.run(["systemctl", "disable", "--now", UNITS[1]], check=False)
            for unit in UNITS:
                target = Path("/etc/systemd/system") / unit
                if (folder / unit).exists():
                    shutil.copy2(folder / unit, target)
                else:
                    target.unlink(missing_ok=True)
            subprocess.run(["systemctl", "daemon-reload"], check=False)
            if timer_was_enabled:
                subprocess.run(["systemctl", "enable", UNITS[1]], check=False)
            if timer_was_active:
                subprocess.run(["systemctl", "start", UNITS[1]], check=False)
        if stopped:
            for name in files:
                target = PROJECT / name
                if name in existed:
                    shutil.copy2(folder / "files" / name, target)
                else:
                    target.unlink(missing_ok=True)
            shutil.copy2(folder / "environment.before", ENVIRONMENT)
            subprocess.run(["systemctl", "restart", SERVICE], check=False)
        print("Deployment failed; previous code/config restored. DB was not replaced. Backup: " + str(folder), file=sys.stderr)
        raise
    finally:
        engine.dispose()


def main():
    if os.geteuid() != 0:
        raise RuntimeError('Run the release as root on the designated server.')
    with Path('/run/lock/vicabc-maintenance.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        return release_main()


if __name__ == "__main__":
    main()
