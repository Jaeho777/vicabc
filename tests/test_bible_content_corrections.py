"""Title migration guards and source reimport regression checks; isolated SQLite."""
import importlib.util
import json
from pathlib import Path
import sys
import tempfile
from unittest import TestCase

from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]


def script(name):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


class BibleContentCorrectionsTests(TestCase):
    def setUp(self):
        self.module = script("apply_bible_content_corrections")
        self.rules = json.loads((ROOT / "app/data/bible_story_corrections.json").read_text())
        self.rule = self.rules["chapter_titles"]["4:1"]
        self.english = "Naomi, who no longer had her husband, heard that the Lord had blessed His people with food again."
        self.engine = create_engine("sqlite://")
        with self.engine.begin() as connection:
            connection.execute(text("CREATE TABLE chapters (id INTEGER PRIMARY KEY, grade INTEGER, `order` INTEGER, category TEXT, title TEXT, semester INTEGER)"))
            connection.execute(text("CREATE TABLE stories (id INTEGER PRIMARY KEY, chapter_id INTEGER, `order` INTEGER, english_text TEXT)"))
            connection.execute(text("INSERT INTO chapters VALUES (40,4,1,'초등',:title,2),(39,3,12,'초등','Unrelated title',1)"), {"title": self.rule["from"]})
            connection.execute(text("INSERT INTO stories VALUES (1,40,1,:english)"), {"english": self.english})

    def tearDown(self):
        self.engine.dispose()

    def test_only_the_reviewed_title_changes_and_second_run_is_a_noop(self):
        with self.engine.begin() as connection:
            changes = self.module.plan_titles(connection, self.rules)
            self.assertEqual(len(changes), 1)
            self.module.apply_titles(connection, changes)
            rows = list(connection.execute(text("SELECT id,title,semester FROM chapters ORDER BY id")))
            self.assertEqual(rows, [(39, "Unrelated title", 1), (40, self.rule["to"], 2)])
            self.assertEqual(self.module.plan_titles(connection, self.rules), [])
            self.assertEqual(connection.execute(text("SELECT english_text FROM stories")).scalar_one(), self.english)

    def test_changed_title_or_chapter_text_requires_re_review(self):
        with self.engine.begin() as connection:
            connection.execute(text("UPDATE chapters SET title='Manually edited title' WHERE id=40"))
            with self.assertRaises(RuntimeError):
                self.module.plan_titles(connection, self.rules)
            connection.execute(text("UPDATE chapters SET title=:title WHERE id=40"), {"title": self.rule["from"]})
            connection.execute(text("UPDATE stories SET english_text='Different chapter'"))
            with self.assertRaises(RuntimeError):
                self.module.plan_titles(connection, self.rules)

    def test_duplicate_curriculum_position_is_not_guessed(self):
        with self.engine.begin() as connection:
            connection.execute(text("INSERT INTO chapters VALUES (41,4,1,'초등',:title,1)"), {"title": self.rule["from"]})
            with self.assertRaises(RuntimeError):
                self.module.plan_titles(connection, self.rules)

    def test_failed_second_update_rolls_back_the_first_update(self):
        with self.assertRaises(RuntimeError):
            with self.engine.begin() as connection:
                changes = self.module.plan_titles(connection, self.rules)
                self.module.apply_titles(connection, changes + [{"id": 999, "before": "missing", "after": "wrong"}])
        with self.engine.connect() as connection:
            self.assertEqual(connection.execute(text("SELECT title FROM chapters WHERE id=40")).scalar_one(), self.rule["from"])

    def test_reimporting_old_markdown_does_not_reintroduce_the_wrong_title(self):
        importer = script("import_bible_story_markdown")
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "content.md"
            source.write_text(f"Grade 4\n1. {self.rule['from']}\n4-1-1. {self.english}\n", encoding="utf-8")
            parsed = importer.parse_markdown(source)
            self.assertEqual(parsed[4][1].title, self.rule["to"])
