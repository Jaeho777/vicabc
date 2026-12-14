#!/usr/bin/env python3
"""Guarded, idempotent title correction. Default is read-only; --apply backs up.

Production only: uses the existing service environment, never command-line secrets.
Only the reviewed chapter title may change; student data and all other rows stay put.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
CORRECTIONS = ROOT / "app/data/bible_story_corrections.json"


def text_digest(value):
    normalized = re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", value).casefold())
    return hashlib.sha256(normalized.encode()).hexdigest()


def plan_titles(connection, corrections):
    from sqlalchemy import text

    if corrections.get("version") != 1:
        raise ValueError("Unsupported Bible content corrections")
    updates = []
    for key, rule in corrections["chapter_titles"].items():
        grade, order = map(int, key.split(":"))
        rows = connection.execute(text(
            "SELECT id, title FROM chapters WHERE grade=:grade AND `order`=:position AND category=:category"
        ), {"grade": grade, "position": order, "category": "초등"}).mappings().all()
        if len(rows) != 1:
            raise RuntimeError("Ambiguous or missing chapter: " + key)
        row = rows[0]
        if row["title"] not in (rule["from"], rule["to"]):
            raise RuntimeError("Chapter title changed since review: " + key)
        first = connection.execute(text(
            "SELECT english_text FROM stories WHERE chapter_id=:id AND `order`=1"
        ), {"id": row["id"]}).scalars().all()
        if len(first) != 1 or text_digest(first[0]) != rule["first_text_sha256"]:
            raise RuntimeError("Chapter content changed since review: " + key)
        if row["title"] != rule["to"]:
            updates.append({"id": row["id"], "before": row["title"], "after": rule["to"]})
    return updates


def apply_titles(connection, updates):
    from sqlalchemy import text

    before = [dict(row) for row in connection.execute(text("SELECT * FROM chapters ORDER BY id")).mappings()]
    expected = [{**row} for row in before]
    for change in updates:
        result = connection.execute(text(
            "UPDATE chapters SET title=:after WHERE id=:id AND title=:before"
        ), change)
        if result.rowcount != 1:
            raise RuntimeError("Concurrent title change; correction rolled back")
        for row in expected:
            if row["id"] == change["id"]:
                row["title"] = change["after"]
    after = [dict(row) for row in connection.execute(text("SELECT * FROM chapters ORDER BY id")).mappings()]
    if after != expected:
        raise RuntimeError("Unexpected chapter change; correction rolled back")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    if ROOT != Path("/var/www/voca_app") or os.geteuid() != 0:
        raise RuntimeError("Run only as root on the designated existing server")
    sys.path.insert(0, str(ROOT))
    from deploy.release_school import SERVICE, backup_database, fingerprints, run, service_environment
    from sqlalchemy import create_engine, text

    engine = create_engine(service_environment())
    if engine.url.get_backend_name() != "mysql" or engine.url.database != "voca_app":
        raise RuntimeError("Unexpected production database")
    rules = json.loads(CORRECTIONS.read_text())
    with engine.connect() as connection:
        preview = plan_titles(connection, rules)
    if not args.apply or not preview:
        print(json.dumps({"apply": args.apply, "pending_titles": len(preview), "database_writes": 0}))
        engine.dispose()
        return
    backup = Path(tempfile.mkdtemp(prefix="bible-title-20261208-", dir="/opt/vicabc-backups"))
    stopped, committed = False, False
    changes = []
    try:
        run("systemctl", "stop", SERVICE)
        stopped = True
        before = fingerprints(engine)
        backup_database(engine, backup)
        (backup / "before.json").write_text(json.dumps(before, indent=2))
        with engine.begin() as connection:
            changes = plan_titles(connection, rules)
            apply_titles(connection, changes)
        committed = True
        after = fingerprints(engine)
        unexpected = [key for key in set(before) | set(after) if key != "chapters" and before.get(key) != after.get(key)]
        if unexpected:
            raise RuntimeError("Unexpected data change: " + ", ".join(unexpected))
        (backup / "after.json").write_text(json.dumps(after, indent=2))
        (backup / "titles.json").write_text(json.dumps(changes, ensure_ascii=False, indent=2))
        print(json.dumps({"backup": str(backup), "corrected_titles": len(changes), "other_tables_unchanged": len(before)-1}))
    except Exception:
        if committed:
            with engine.begin() as connection:
                for change in changes:
                    connection.execute(text("UPDATE chapters SET title=:before WHERE id=:id AND title=:after"), change)
        raise
    finally:
        if stopped:
            run("systemctl", "start", SERVICE)
        engine.dispose()


if __name__ == "__main__":
    main()
