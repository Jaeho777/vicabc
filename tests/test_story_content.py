"""Guards of the Story translation and recording import; isolated SQLite, synthetic sentences."""
import copy
import importlib.util
from pathlib import Path
import tempfile
from unittest import TestCase

from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("story_content", ROOT / "scripts/apply_story_content.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

LESSONS = {"version": 1, "chapters": [{"grade": 1, "order": 1, "title": "Demo", "sentences": [
    {"order": 1, "english": "One.", "korean": "하나.", "replaces": "틀린 해석"},
    {"order": 2, "english": "Two.", "korean": "“둘.”", "replaces": ""},
]}]}


class StoryContentTests(TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://", poolclass=StaticPool)
        self.saved = []
        with self.engine.begin() as connection:
            connection.execute(text("CREATE TABLE chapters (id INTEGER PRIMARY KEY, grade INTEGER, `order` INTEGER, category TEXT, title TEXT)"))
            connection.execute(text("CREATE TABLE stories (id INTEGER PRIMARY KEY, chapter_id INTEGER, `order` INTEGER, english_text TEXT, korean_text TEXT, audio_filename TEXT)"))
            connection.execute(text("INSERT INTO chapters VALUES (6,1,1,'초등','Demo')"))
            connection.execute(text("INSERT INTO stories VALUES (1,6,1,'One.','틀린 해석','a.mp3'),(2,6,2,'Two.','',NULL)"))

    def tearDown(self):
        self.engine.dispose()

    def rows(self):
        with self.engine.connect() as connection:
            return [tuple(row) for row in connection.execute(text("SELECT id,english_text,korean_text,audio_filename FROM stories ORDER BY id"))]

    def change(self, statement):
        with self.engine.begin() as connection:
            connection.execute(text(statement))

    def run_tool(self, source=LESSONS, **options):
        return tool.run(self.engine, source, save=self.saved.append, **options)

    def assert_refused(self, source=LESSONS):
        before = self.rows()
        with self.assertRaises((RuntimeError, ValueError)):
            self.run_tool(source, apply=True)
        self.assertEqual((self.rows(), self.saved), (before, []))

    def test_rehearsal_reports_the_changes_but_keeps_the_database(self):
        before = self.rows()
        result = self.run_tool()
        self.assertEqual((result["sentences"], result["changes"], result["filled_blank"]), (2, 2, 1))
        self.assertFalse(result["saved_to_database"])
        self.assertEqual((self.rows(), self.saved), (before, []))

    def test_apply_changes_only_korean_text_and_can_be_repeated_and_restored(self):
        before = self.rows()
        self.assertTrue(self.run_tool(apply=True)["saved_to_database"])
        self.assertEqual(self.rows(), [(1, "One.", "하나.", "a.mp3"), (2, "Two.", "“둘.”", None)])
        self.assertEqual(self.run_tool(apply=True)["changes"], 0)
        self.assertEqual(len(self.saved), 1)
        self.run_tool(self.saved[0], restore=True, apply=True)
        self.assertEqual(self.rows(), before)

    def test_anything_changed_since_the_review_stops_the_whole_run(self):
        for statement, undo in (
            ("UPDATE stories SET english_text='New.' WHERE id=2", "UPDATE stories SET english_text='Two.' WHERE id=2"),
            ("UPDATE stories SET korean_text='선생님이 고침' WHERE id=2", "UPDATE stories SET korean_text='' WHERE id=2"),
            ("UPDATE chapters SET title='Other'", "UPDATE chapters SET title='Demo'"),
            ("INSERT INTO stories VALUES (3,6,3,'Three.','','c.mp3')", "DELETE FROM stories WHERE id=3"),
            ("INSERT INTO chapters VALUES (7,1,1,'초등','Demo')", "DELETE FROM chapters WHERE id=7"),
        ):
            with self.subTest(statement):
                self.change(statement)
                self.assert_refused()
                self.change(undo)

    def test_blank_translation_is_refused(self):
        lessons = copy.deepcopy(LESSONS)
        lessons["chapters"][0]["sentences"][1]["korean"] = " "
        self.assert_refused(lessons)

    def test_failed_backup_leaves_the_database_unchanged(self):
        def broken(_updates):
            raise OSError("disk full")

        before = self.rows()
        with self.assertRaises(OSError):
            tool.run(self.engine, LESSONS, apply=True, save=broken)
        self.assertEqual(self.rows(), before)

    def test_restore_does_not_overwrite_later_edits(self):
        self.run_tool(apply=True)
        self.change("UPDATE stories SET korean_text='나중에 고침' WHERE id=2")
        with self.assertRaises(RuntimeError):
            self.run_tool(self.saved[0], restore=True, apply=True)

    def test_recordings_are_relinked_only_when_the_files_exist(self):
        lessons = copy.deepcopy(LESSONS)
        first, second = lessons["chapters"][0]["sentences"]
        first["audio"] = "a.mp3"  # already right, so it needs no reviewed old value
        second.update(audio="b.mp3", audio_replaces=None)
        before = self.rows()
        with tempfile.TemporaryDirectory() as folder:
            options = {"field": "audio_filename", "recordings": Path(folder)}
            result = self.run_tool(lessons, **options)
            self.assertEqual((result["changes"], result["missing_recordings"]), (1, 1))
            with self.assertRaises(RuntimeError):
                self.run_tool(lessons, apply=True, **options)
            self.assertEqual((self.rows(), self.saved), (before, []))
            (Path(folder) / "b.mp3").touch()
            self.run_tool(lessons, apply=True, **options)
            self.assertEqual(self.rows(), [before[0], (2, "Two.", "", "b.mp3")])
            self.run_tool(self.saved[0], restore=True, apply=True, **options)
        self.assertEqual(self.rows(), before)
