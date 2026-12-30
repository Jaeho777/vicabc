"""VOCA and Village lists, lesson pages and exam results a student sees."""

import json
import re

from support import school as fixtures

from app.extensions import db
from app.models import Level, Vocabulary
from app.models.certification import Certification
from app.models.village_course_attempt import VillageCourseAttempt
from app.models.village_progress import VillageProgress
from app.services.lessons import lesson_info, short_date, word_picture


class StudyPageTests(fixtures.SchoolFixture):
    def page(self, path, status=200):
        response = self.client.get(path)
        self.assertEqual(response.status_code, status, path)
        return response.get_data(as_text=True)

    def add_course(self, name, category, words=2):
        level = Level(name=name, category=category)
        db.session.add(level)
        db.session.flush()
        for number in range(words):
            db.session.add(Vocabulary(
                word=f"word{number}", meaning=f"뜻{number}", part_of_speech="명", level_id=level.id,
            ))
        db.session.commit()
        return level

    def answer(self, level, word_id, speaking, writing):
        response = self.client.post("/exam/save_voca_result", json={
            "level_id": level.id, "vocabulary_id": word_id,
            "speaking_score": speaking, "english_writing_score": writing,
        })
        return response.get_json()

    def test_old_exam_list_opens_the_voca_list_with_exams_of_older_courses(self):
        older = self.add_course("초등1-G1-학교", "초등")
        self.sign_in(self.student)
        self.assertEqual(self.client.get("/exam/voca").headers["Location"], "/voca/")
        html = self.page("/voca/")
        self.assertIn("이전 과정 시험", html)
        self.assertIn(f"/exam/voca/level/{older.id}/start", html)
        self.assertNotIn("과정 관리", html)
        self.assertNotIn("delete_level", html)

    def test_only_the_top_administrator_moves_courses_to_the_trash_and_back(self):
        older = self.add_course("초등1-G1-학교", "초등")
        self.sign_in(self.admin)
        self.assertIn(f"/admin/delete_level/{older.id}", self.page("/voca/"))
        self.client.post(f"/admin/delete_level/{older.id}")
        html = self.page("/voca/")
        self.assertIn(f"/admin/restore_level/{older.id}", html)
        self.assertNotIn(f"/exam/voca/level/{older.id}/start", html)
        self.client.post(f"/admin/restore_level/{older.id}")
        self.assertIn(f"/exam/voca/level/{older.id}/start", self.page("/voca/"))

    def test_result_lists_failed_words_first_and_survives_a_reload(self):
        level = self.add_course("초등1-G1-학교", "초등")
        self.sign_in(self.student)
        self.client.get(f"/exam/voca/level/{level.id}/start")
        with self.client.session_transaction() as session:
            order = list(session[f"exam_voca_level_{level.id}"])
        self.assertEqual(
            self.answer(level, order[0], 100, 90),
            {"success": True, "total_score": 95, "passed": True},
        )
        self.assertFalse(self.answer(level, order[1], 100, 0)["passed"])
        html = self.page(f"/exam/voca/level/{level.id}/result")
        self.assertIn("2개 단어 중 1개 합격", html)
        numbers = re.findall(r'<span class="row-no h3">(\d+)</span>', html)
        self.assertEqual(numbers, ["2", "1"])
        self.assertIn(f"/practice/word/{order[1]}", html)
        self.assertNotIn(f"/practice/word/{order[0]}", html)
        # Reloading shows the saved score again without saving a second result.
        self.assertIn(">72<", self.page(f"/exam/voca/level/{level.id}/result"))
        saved = Certification.query.filter_by(level_id=level.id).all()
        self.assertEqual([(item.score, item.passed) for item in saved], [(72, False)])
        self.assertIn("최근 시험 72점 불합격", self.page(f"/voca/level/{level.id}"))

    def test_village_talk_page_carries_every_line_recording_and_picture(self):
        self.sign_in(self.student)
        html = self.page("/village/4/talk/3")
        data = json.loads(re.search(r'id="item">(.*?)</script>', html, re.S)[1])
        self.assertEqual(len(data["talks"]), 12)
        first = data["talks"][0]
        self.assertEqual((first["ask"], first["say"]), ("Who is she?", "She is my sister."))
        self.assertEqual(first["answer"], "Who is she? She is my sister.")
        self.assertTrue(first["audio"].endswith("4.1a.m4a"))
        self.assertTrue(first["example"].endswith("4.1b.m4a"))
        self.assertTrue(first["picture"])
        self.assertEqual(VillageProgress.query.count(), 0)  # saved by the page, not by GET
        for path in ("/village/4/talk/0", "/village/4/talk/13", "/village/17/talk/1", "/village/17"):
            self.page(path, 404)

    def test_village_list_shows_the_picture_of_the_lesson_to_continue(self):
        self.sign_in(self.student)
        for number in (4, 6):
            VillageProgress.query.delete()
            db.session.add(VillageProgress(user_id=self.student.id, village_number=number, lesson_number=2))
            db.session.commit()
            scene = re.search(r'class="hero scene".*?</section>', self.page("/village/"), re.S)[0]
            self.assertIn(f'/village/{number}/talk/2', scene)
            self.assertIn(f'data-pic="{lesson_info(number)["partner"]}"', scene)

    def test_village_pages_show_the_saved_place_and_the_latest_exam(self):
        self.sign_in(self.student)
        self.assertIn("대화 시작하기", self.page("/village/4"))
        db.session.add(VillageProgress(user_id=self.student.id, village_number=4, lesson_number=3))
        for score, passed in ((80.0, True), (62.5, False)):
            db.session.add(VillageCourseAttempt(
                user_id=self.student.id, village_number=4, prompts_json="[]", results_json="[]",
                completed=True, score=score, passed=passed,
            ))
        db.session.commit()
        lesson = self.page("/village/4")
        self.assertIn("3번부터 대화하기", lesson)
        self.assertIn("최근 시험 62.5점 불합격", lesson)
        listing = self.page("/village/")
        self.assertIn('href="/village/4/talk/3"', listing)
        self.assertIn("시험 62.5점", listing)
        self.assertIn('<span class="badge pass">인증</span>', listing)  # one pass is kept

    def test_free_talk_starts_only_after_the_guide_page(self):
        self.sign_in(self.student)
        self.assertIn("/village/exam/talk", self.page("/village/exam"))
        with self.client.session_transaction() as session:
            self.assertNotIn("village_exam", session)
        self.page("/village/exam/talk")
        with self.client.session_transaction() as session:
            self.assertEqual(session["village_exam"]["turn_index"], 0)

    def test_lesson_names_and_missing_pictures(self):
        self.assertEqual(lesson_info(14)["name"], "4학년 2과 교통수단")
        self.assertIsNone(lesson_info(17))
        self.assertIsNone(word_picture("no such word"))
        self.assertEqual(short_date(None), "")


if __name__ == "__main__":
    import unittest

    unittest.main()
