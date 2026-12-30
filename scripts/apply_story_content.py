#!/usr/bin/env python3
"""Put reviewed translations or recording names into stories; nothing else changes.

Reads the lessons JSON from standard input and changes one column: korean_text,
or audio_filename with --audio. The default is a rehearsal: every
update runs in one transaction, is verified and then rolled back. --apply saves
the previous text (before.json) and a database dump in a new root-only folder
first; new recordings must already be on the server. --restore reads such a before.json instead and puts the old text back.

Production only: uses the running service's environment, never command-line secrets.
"""
import argparse
from datetime import datetime
import fcntl
import json
import os
from pathlib import Path
import sys

PROJECT = Path("/var/www/voca_app")
BACKUPS = Path("/opt/vicabc-backups")
# The nightly backup and code releases hold the same lock.
LOCK = Path("/run/lock/vicabc-maintenance.lock")
RECORDINGS = PROJECT / "app/static/audio/stories"
# Column -> the names of its new and its reviewed old value in the lessons.
FIELDS = {"korean_text": ("korean", "replaces"), "audio_filename": ("audio", "audio_replaces")}


def read_rows(connection, lock=False):
    from sqlalchemy import text

    suffix = " FOR UPDATE" if lock and connection.dialect.name == "mysql" else ""
    return [
        dict(row)
        for row in connection.execute(text("SELECT * FROM stories ORDER BY id" + suffix)).mappings()
    ]


def plan_changes(connection, lessons, field):
    """Match every live sentence to its reviewed one, or refuse the whole run."""
    from sqlalchemy import text

    new, old = FIELDS[field]
    if lessons.get("version") != 1:
        raise ValueError("Unsupported Story lessons")
    chapters = {}
    for row in connection.execute(text(
        "SELECT id, grade, `order` AS position, title FROM chapters WHERE category=:category"
    ), {"category": "초등"}).mappings():
        key = (row["grade"], row["position"])
        if key in chapters:
            raise RuntimeError(f"Ambiguous chapter: {key}")
        chapters[key] = row
    live = {}
    for row in read_rows(connection, lock=True):
        key = (row["chapter_id"], row["order"])
        if key in live:
            raise RuntimeError(f"Ambiguous sentence: {key}")
        live[key] = row
    total, updates = len(live), []
    for lesson in lessons["chapters"]:
        name = f"{lesson['grade']}-{lesson['order']}"
        chapter = chapters.get((lesson["grade"], lesson["order"]))
        if chapter is None or chapter["title"] != lesson["title"]:
            raise RuntimeError("Chapter changed since review: " + name)
        for item in lesson["sentences"]:
            label = f"{name}-{item['order']}"
            row = live.pop((chapter["id"], item["order"]), None)
            if row is None or row["english_text"] != item["english"]:
                raise RuntimeError("Sentence changed since review: " + label)
            if not (item[new] or "").strip():
                raise ValueError(f"Empty {field}: {label}")
            if row[field] == item[new]:
                continue
            if row[field] != item.get(old, item[new]):
                raise RuntimeError(f"{field} edited since review: {label}")
            updates.append({"id": row["id"], "before": row[field], "after": item[new]})
    if live:
        raise RuntimeError(f"{len(live)} live sentences were not reviewed")
    return total, updates


def plan_restore(connection, saved, field):
    current = {row["id"]: row[field] for row in read_rows(connection, lock=True)}
    updates = []
    for change in saved:
        if current.get(change["id"]) == change["before"]:
            continue
        if current.get(change["id"]) != change["after"]:
            raise RuntimeError(f"{field} edited after the import: story {change['id']}")
        updates.append({"id": change["id"], "before": change["after"], "after": change["before"]})
    return len(current), updates


def apply_updates(connection, updates, field):
    """Update, then compare the whole table: only the planned cells may differ."""
    from sqlalchemy import text

    expected = read_rows(connection)
    planned = {change["id"]: change["after"] for change in updates}
    for row in expected:
        row[field] = planned.get(row["id"], row[field])
    for change in updates:
        result = connection.execute(
            text(f"UPDATE stories SET {field}=:after WHERE id=:id"),
            {"id": change["id"], "after": change["after"]},
        )
        if result.rowcount != 1:
            raise RuntimeError(f"Story {change['id']} was not updated; rolled back")
    if read_rows(connection) != expected:
        raise RuntimeError("Unexpected stories change; rolled back")


def run(engine, source, field="korean_text", restore=False, apply=False, save=None, recordings=None):
    """One transaction. Without apply it always ends in a rollback."""
    with engine.connect() as connection:
        with connection.begin() as transaction:
            total, updates = (plan_restore if restore else plan_changes)(connection, source, field)
            missing = [
                change["after"] for change in updates
                if recordings and change["after"] and not (recordings / change["after"]).is_file()
            ]
            if apply and missing:
                raise RuntimeError(f"{len(missing)} recordings are not on the server: {missing[0]}")
            apply_updates(connection, updates, field)
            if apply and updates:
                save(updates)
                transaction.commit()
            else:
                transaction.rollback()
    return {
        "mode": "restore" if restore else "change",
        "column": field,
        "sentences": total,
        "changes": len(updates),
        "filled_blank": sum(not (change["before"] or "").strip() for change in updates),
        "missing_recordings": len(missing),
        "saved_to_database": bool(apply and updates),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--restore", action="store_true")
    parser.add_argument("--audio", action="store_true", help="change audio_filename instead of korean_text")
    args = parser.parse_args()
    if not (PROJECT / "app/config.py").is_file() or os.geteuid() != 0:
        raise RuntimeError("Run only as root on the designated existing server")
    field = "audio_filename" if args.audio else "korean_text"
    source = json.load(sys.stdin)
    sys.path.insert(0, str(PROJECT))
    from deploy.release_school import backup_database, service_environment
    from sqlalchemy import create_engine

    def save(updates):
        folder = BACKUPS / (f"story-{'audio' if args.audio else 'korean'}-" + datetime.now().strftime("%Y%m%d-%H%M%S"))
        folder.mkdir(mode=0o700)
        with os.fdopen(os.open(folder / "before.json", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as output:
            json.dump(updates, output, ensure_ascii=False, indent=1)
        # A separate connection: it reads the last committed, still unchanged data.
        backup_database(engine, folder)
        print(json.dumps({"backup": str(folder)}), flush=True)

    with LOCK.open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        engine = create_engine(service_environment())
        try:
            if engine.url.get_backend_name() != "mysql" or engine.url.database != "voca_app":
                raise RuntimeError("Unexpected production database")
            print(json.dumps(run(
                engine, source, field, args.restore, args.apply, save, RECORDINGS if args.audio else None)))
        finally:
            engine.dispose()


if __name__ == "__main__":
    main()
