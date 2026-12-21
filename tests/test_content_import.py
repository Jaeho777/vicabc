"""Content imports use real XLSX files and an isolated, synthetic database."""

import io

from openpyxl import Workbook

from app.extensions import db
from app.models import Chapter, Story
from app.routes.content import content_bp
from support import school as fixtures


class ContentImportTests(fixtures.SchoolFixture):
    def setUp(self):
        super().setUp()
        self.app.register_blueprint(content_bp)
        self.sign_in(self.admin)

    def worksheet(self, text="A new story.", audio=None):
        book = Workbook()
        sheet = book.active
        sheet.append(["학년", "학기", "챕터순서", "챕터제목", "스토리순서", "한국어텍스트", "영어텍스트", "오디오파일명"])
        sheet.append([1, 1, 2, "가상 교재", 1, "새 이야기", text, audio])
        stream = io.BytesIO()
        book.save(stream)
        book.close()
        stream.seek(0)
        return stream

    def upload(self, text="A new story.", **extra):
        return self.client.post("/content/story/import", data={
            "csrf_token": "school-test-csrf",
            "story_file": (self.worksheet(text), "stories.xlsx"),
            **extra,
        })

    def test_import_forms_render_and_include_csrf(self):
        for path in ("/content/story/import", "/content/vocabulary/import"):
            response = self.client.get(path)
            self.assertEqual(response.status_code, 200)
            self.assertIn('name="csrf_token"', response.get_data(as_text=True))
        html = self.client.get("/content/story/import").get_data(as_text=True)
        self.assertNotIn('name="audio_zip"', html)
        self.assertNotIn("업로드 및 미리보기", html)

    def test_missing_csrf_cannot_import(self):
        response = self.upload(csrf_token="")
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Chapter.query.count(), 1)

    def test_story_text_import_commits_without_undefined_audio_variables(self):
        response = self.upload()
        self.assertEqual(response.status_code, 200)
        self.assertIn("1개의 새 스토리", response.get_data(as_text=True))
        story = Story.query.filter_by(english_text="A new story.").one()
        self.assertIsNone(story.audio_filename)
        self.assertEqual(story.order, 1)

    def test_import_same_chapter_and_order_updates_instead_of_duplicates(self):
        self.upload()
        self.upload("Revised story.")
        self.assertEqual(Chapter.query.count(), 2)
        self.assertEqual(Story.query.count(), 2)
        self.assertEqual(Story.query.filter_by(english_text="Revised story.").count(), 1)

    def test_unimplemented_audio_zip_is_explicitly_rejected_without_db_change(self):
        response = self.upload(audio_zip=(io.BytesIO(b"not-an-archive"), "audio.zip"))
        self.assertEqual(response.status_code, 400)
        self.assertIn("ZIP 업로드는 지원하지 않습니다", response.get_data(as_text=True))
        self.assertEqual(Chapter.query.count(), 1)

    def test_student_cannot_import_curriculum(self):
        self.sign_in(self.student)
        self.assertEqual(self.upload().status_code, 302)
        self.assertEqual(Chapter.query.count(), 1)

    def test_invalid_workbook_does_not_leave_partial_chapter(self):
        response = self.upload(story_file=(io.BytesIO(b"invalid"), "stories.xlsx"))
        self.assertEqual(response.status_code, 200)
        self.assertIn("파일 처리 중 오류", response.get_data(as_text=True))
        self.assertEqual(Chapter.query.count(), 1)
