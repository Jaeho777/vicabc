"""Bible Story lists, story page, practice and exam screens a student sees."""

import json
import re
from unittest.mock import patch

from support import school as fixtures

from app.extensions import db
from app.models import Chapter, Story
from app.models.story_certification import StoryCertification
from app.models.story_progress import StoryProgress
from app.services import story_lessons


BOOK = {
    "title": "when god made everything!", "korean": "모든 것을 만드신 날",
    "pages": [[1], [1, 1]], "key": [2], "more": [[3, "Only in the book.", "책에만 있어요."]],
    "words": [["fall asleep", "잠들다"]], "verses": [["창세기 1장", ["1. 말씀 하나.", "2. 말씀 둘."]]],
}
QUIZ = [{"ask": "고르세요.", "text": "A ___ .", "o": ["x", "y"], "a": 1}, {"ask": "왜 그랬나요?", "at": [2]}]


class StoryPageTests(fixtures.SchoolFixture):
    def setUp(self):
        super().setUp()
        self.tale = Chapter(title="When God Made Everything", grade=2, semester=1, order=3, category="초등")
        db.session.add(self.tale)
        db.session.flush()
        self.lines = [
            Story(chapter_id=self.tale.id, order=number * 10,
                  english_text=f"Secret sentence {number}.", korean_text=f"비밀 문장 {number}",
                  audio_filename=f"{number}.m4a")
            for number in (1, 2)
        ]
        db.session.add_all(self.lines)
        db.session.commit()
        self.sign_in(self.student)

    def page(self, path, status=200):
        response = self.client.get(path)
        self.assertEqual(response.status_code, status, path)
        return response.get_data(as_text=True)

    def study(self, line, score):
        token = json.loads(re.search(
            r'id="item">(.*?)</script>', self.page(f"/story/chapter/{self.tale.id}/practice/1"), re.S
        )[1])["token"]
        return self.client.post("/story/save_progress", headers={"X-CSRF-Token": token}, json={
            "story_id": line.id, "speaking_score": score,
            "english_writing_score": score, "korean_writing_score": score,
        }).get_json()

    def submit(self, number, speaking=100):
        line = self.lines[number - 1]
        with self.client.session_transaction() as session:
            session[f"story_exam_speaking_scores_{self.tale.id}"] = {
                **session.get(f"story_exam_speaking_scores_{self.tale.id}", {}), str(line.id): speaking,
            }
        return self.client.post("/story/save_story_exam_result", json={
            "chapter_id": self.tale.id, "story_id": line.id,
            "english_input": line.english_text, "korean_input": line.korean_text,
        }).get_json()

    def test_old_exam_lists_open_the_new_story_lists(self):
        for old, new in (
            ("/story/exam", "/story/"),
            ("/story/exam/grade/2", "/story/grade/2"),
            ("/story/exam/grade/2/semester/1", "/story/grade/2/semester/1"),
        ):
            self.assertEqual(self.client.get(old).headers["Location"], new)

    def test_story_page_continues_at_the_last_opened_sentence(self):
        path = f"/story/chapter/{self.tale.id}"
        self.assertIn("학습 시작하기", self.page(path))
        self.page(path + "/practice/2")
        self.assertIn("2번 문장부터 이어서", self.page(path))
        # Positions, not the stored order values (10, 20), are used in addresses.
        self.assertIn(f'href="{path}/practice/2"', self.page("/story/"))

    def test_card_and_story_page_show_certified_sentences(self):
        self.assertEqual(self.study(self.lines[0], 79)["status"], 1)
        self.assertIn("학습중", self.page("/story/grade/2"))
        self.assertEqual(self.study(self.lines[0], 80)["status"], 2)
        self.assertIn("인증 1 / 2", self.page("/story/grade/2"))
        self.assertIn("인증 80점", self.page(f"/story/chapter/{self.tale.id}"))
        self.assertEqual(StoryProgress.query.filter_by(story_id=self.lines[0].id).one().status, 2)

    def test_grade_card_shows_the_state_of_all_its_stories(self):
        grade = Chapter.query.filter_by(grade=2).all()
        self.assertEqual(grade, [self.tale])

        def badge():
            html = self.page("/story/")
            return re.search(r'href="/story/grade/2".*?</a>', html, re.S)[0]

        self.assertNotIn("badge", badge())
        self.study(self.lines[0], 90)
        self.assertIn("학습중", badge())
        self.study(self.lines[1], 90)
        self.assertIn("인증", badge())

    def test_exam_never_sends_the_answer_to_the_browser(self):
        self.client.get(f"/story/exam/chapter/{self.tale.id}/start")
        html = self.page(f"/story/exam/chapter/{self.tale.id}/exam/1")
        self.assertNotIn("Secret sentence", html)
        self.assertNotIn("비밀 문장", html)
        self.assertIn("1.m4a", html)

    def test_result_lists_failed_sentences_first_and_survives_a_reload(self):
        self.client.get(f"/story/exam/chapter/{self.tale.id}/start")
        result = f"/story/exam/chapter/{self.tale.id}/result"
        self.assertEqual(self.submit(1)["total_score"], 100)
        self.assertIn("/exam/2", self.client.get(result).headers["Location"])
        self.assertEqual(self.submit(2, speaking=0)["total_score"], 60)
        html = self.page(result)
        self.assertIn("2문장 중 1문장 합격", html)
        self.assertLess(html.index("Secret sentence 2."), html.index("Secret sentence 1."))
        self.assertIn(f"/story/chapter/{self.tale.id}/practice/2", html)
        again = self.page(result)
        self.assertIn("data-score>80<", again)
        self.assertNotIn("문장별 점수", again)
        self.assertEqual(StoryCertification.query.count(), 1)
        self.assertIn("최근 시험 80점 불합격", self.page(f"/story/chapter/{self.tale.id}"))
        self.assertIn("다시 도전", self.page("/story/grade/2"))

    def test_story_without_every_recording_offers_no_exam(self):
        self.lines[1].audio_filename = None
        db.session.commit()
        path = f"/story/chapter/{self.tale.id}"
        self.assertNotIn(f"/story/exam/chapter/{self.tale.id}/start", self.page(path))
        self.assertEqual(
            self.client.get(f"/story/exam/chapter/{self.tale.id}/start").headers["Location"], path
        )

    def test_textbook_picture_and_original_crop_are_shown(self):
        crop = {"aspect_ratio": 1.5, "width": 120.0, "height": 110.0, "left": -10.0, "top": -5.0}
        visuals = [{"path": "images/a.webp", "crop": crop, "width": 9, "height": 6}]
        with patch("app.routes.story_views.learning.story_visuals", return_value=visuals):
            html = self.page(f"/story/chapter/{self.tale.id}/practice/1")
        self.assertIn("aspect-ratio:1.500000000", html)
        self.assertIn("left:-10.000000000%", html)

    def with_book(self, **parts):
        lessons = {"2:3": {**BOOK, **parts}}
        return patch.object(story_lessons, "_lessons", return_value=lessons)

    def test_story_without_book_data_keeps_the_plain_page(self):
        path = f"/story/chapter/{self.tale.id}"
        with patch.object(story_lessons, "_lessons", return_value={}):
            html = self.page(path)
            for screen in ("/read", "/play"):
                self.assertNotIn(path + screen, html)
                self.assertEqual(self.client.get(path + screen).headers["Location"], path)
        # Book data belongs to one title: another story in the same place never gets it.
        with self.with_book(title="Another Story", quiz=QUIZ):
            self.assertNotIn(path + "/read", self.page(path))

    def test_story_page_shows_words_verses_and_the_game(self):
        path = f"/story/chapter/{self.tale.id}"
        with self.with_book(quiz=QUIZ):
            self.page(path + "/practice/2")
            html = self.page(path)
            self.assertIn("모든 것을 만드신 날", self.page("/story/grade/2"))
        for text in ("모든 것을 만드신 날", "fall asleep", "잠들다", "창세기 1장", "2. 말씀 둘.",
                     path + "/read", path + "/play", "퀴즈", "문제 2개", "2번 문장부터 이어서"):
            self.assertIn(text, html)
        self.assertIn(f'href="{path}/practice/2" data-resume', html)

    def test_reading_uses_the_sentences_and_recordings_of_the_database(self):
        self.lines[0].korean_text = "고친 해석"
        db.session.commit()
        with self.with_book(quiz=QUIZ):
            html = self.page(f"/story/chapter/{self.tale.id}/read")
        pages = html.split('<section class="spread"')[1:]
        self.assertEqual(len(pages), 3)
        self.assertIn("고친 해석", pages[0])
        self.assertIn("audio/stories/1.m4a", pages[0])
        self.assertIn('class="say-line key"', pages[1])
        self.assertIn("Only in the book.", pages[1])
        self.assertEqual(html.count("data-audio="), 2)
        self.assertIn("창세기 1장", pages[2])

    def test_game_is_a_word_search_or_a_quiz_and_saves_nothing(self):
        path = f"/story/chapter/{self.tale.id}/play"

        def game(**parts):
            with self.with_book(**parts):
                return json.loads(re.search(r'id="item">(.*?)</script>', self.page(path), re.S)[1])

        quiz = game(quiz=QUIZ)
        self.assertEqual(quiz["kind"], "quiz")
        self.assertEqual(quiz["quiz"][1]["clues"], [["Secret sentence 2.", "비밀 문장 2"]])
        puzzle = game(grid=["ASLEEP"], find=["ASLEEP"])
        self.assertEqual((puzzle["kind"], puzzle["find"]), ("puzzle", [["ASLEEP", "잠들다"]]))
        self.assertEqual(StoryProgress.query.count() + StoryCertification.query.count(), 0)

    def test_reading_and_games_need_a_login(self):
        self.client.get("/auth/logout")
        for screen in ("read", "play"):
            response = self.client.get(f"/story/chapter/{self.tale.id}/{screen}")
            self.assertIn("/auth/login", response.headers["Location"])
