"""Subject picker, login and the home screen's 'continue studying' card."""

from datetime import datetime, timedelta

from flask import g

from support import school as fixtures
from support.html import Elements

from app.extensions import db
from app.models import Level, Story, Vocabulary
from app.models.certification import Certification
from app.models.school import LearningRecord
from app.models.story_progress import StoryProgress
from app.models.user_progress import UserProgress
from app.models.village_progress import VillageProgress
from app.services.home import continue_learning, first_lesson


class HomeTests(fixtures.SchoolFixture):
    def setUp(self):
        super().setUp()
        request = self.app.test_request_context()
        request.push()
        self.addCleanup(request.pop)

    def home(self, path="/"):
        response = self.client.get(path)
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def sign_out(self):
        with self.client.session_transaction() as session:
            session.clear()
            session["auth_csrf"] = "login-token"
        g.pop("_login_user", None)

    def log_in(self, path="/auth/login", password="1234"):
        return self.client.post(path, data={
            "csrf_token": "login-token", "username": self.student.username,
            "password": password,
        })

    def add_word(self, name, status=0, age=1, level=None):
        """A word, studied `age` minutes ago when status is 1 or 2."""
        item = Vocabulary(
            word=name, meaning=name, part_of_speech="명사", level_id=(level or self.level).id
        )
        db.session.add(item)
        db.session.flush()
        if status:
            self.study(UserProgress, "vocabulary_id", item.id, status, age)
        return item

    def study(self, model, column, key, status, age):
        db.session.add(model(
            user_id=self.student.id, status=status,
            last_studied_at=datetime.utcnow() - timedelta(minutes=age), **{column: key},
        ))
        db.session.commit()

    def test_guest_chooses_a_subject_and_login_opens_it(self):
        self.sign_out()
        links = [a["href"] for tag, a in Elements(self.home()).tags if tag == "a"]
        self.assertEqual(links, ["/auth/login", "/auth/login?next=/exam/math", "/auth/login?next=/reading"])
        page = self.client.get(links[1]).get_data(as_text=True)
        action = next(a["action"] for tag, a in Elements(page).tags if tag == "form")
        self.assertEqual(action, "/auth/login?next=/exam/math")
        self.sign_out()
        self.assertEqual(self.log_in(action).headers["Location"], "/exam/math")

    def test_reading_course_is_in_the_menu_and_says_it_is_not_ready(self):
        self.sign_in(self.student)
        self.assertEqual(self.home().count('href="/reading"'), 2)
        page = self.client.get("/reading").get_data(as_text=True)
        self.assertIn("아직 준비 중이에요.", page)
        self.assertEqual(page.count('href="/reading" aria-current="page"'), 2)
        self.sign_out()
        self.assertEqual(self.log_in("/auth/login?next=/reading").headers["Location"], "/reading")

    def test_login_returns_to_the_page_that_asked_for_it(self):
        self.sign_out()
        asked = self.client.get("/notices").headers["Location"]
        action = next(
            a["action"] for tag, a in
            Elements(self.client.get(asked).get_data(as_text=True)).tags if tag == "form"
        )
        self.sign_out()
        self.assertEqual(self.log_in(action).headers["Location"], "/notices")

    def test_failed_login_keeps_the_typed_name_but_never_the_password(self):
        self.sign_out()
        response = self.log_in(password="wrong-secret")
        html = response.get_data(as_text=True)
        self.assertIn("아이디 또는 비밀번호가 올바르지 않습니다.", html)
        self.assertIn(f'value="{self.student.username}"', html)
        self.assertNotIn("wrong-secret", html)

    def test_logout_returns_to_the_subject_picker(self):
        self.sign_in(self.student)
        self.assertEqual(self.client.get("/auth/logout").headers["Location"], "/")
        g.pop("_login_user", None)
        self.assertIn("공부할 과목을 골라 주세요.", self.home())

    def test_new_student_starts_with_the_first_lesson_of_the_grade(self):
        self.sign_in(self.student)
        html = self.home()
        self.assertIn("첫 학습 시작하기", html)
        self.assertIn(f"/voca/level/{self.level.id}/practice/word/{self.word_id()}", html)
        self.assertIsNone(continue_learning(self.student))

    def word_id(self):
        return Vocabulary.query.filter_by(level_id=self.level.id).order_by(Vocabulary.id).first().id

    def test_continue_opens_the_next_unfinished_word_and_wraps_around(self):
        self.add_word("done", 2, 1)
        card = continue_learning(self.student)
        # Nothing follows the last finished word, so go back to the first gap.
        self.assertEqual(card["url"], f"/voca/level/{self.level.id}/practice/word/{self.word_id()}")
        self.assertEqual(card["done"], 1)
        later = self.add_word("later")
        db.session.commit()
        card = continue_learning(self.student)
        self.assertTrue(card["url"].endswith(f"/word/{later.id}"))
        self.sign_in(self.student)
        html = self.home()
        self.assertIn("이어서 해볼까요?", html)
        self.assertIn(card["url"], html)
        self.assertEqual(self.client.get(card["url"]).status_code, 200)

    def test_finished_lesson_leads_to_its_exam_then_to_another_lesson(self):
        for (key,) in db.session.query(Vocabulary.id).filter_by(level_id=self.level.id).all():
            self.study(UserProgress, "vocabulary_id", key, 2, 1)
        card = continue_learning(self.student)
        self.assertEqual(card["url"], f"/exam/voca/level/{self.level.id}/start")
        db.session.add(Certification(
            user_id=self.student.id, level_id=self.level.id, passed=True, score=90,
        ))
        db.session.commit()
        self.assertEqual(continue_learning(self.student)["url"], "/voca/")

    def test_unfinished_last_word_is_offered_again(self):
        half = self.add_word("half", 1, 1)
        self.add_word("later")
        db.session.commit()
        self.assertTrue(continue_learning(self.student)["url"].endswith(f"/word/{half.id}"))

    def test_opened_but_unfinished_sentence_is_not_skipped(self):
        # Page numbers are positions, even when stored orders have gaps.
        second = Story(
            chapter_id=self.chapter.id, order=5, english_text="Bye", korean_text="안녕"
        )
        db.session.add_all([second, Story(
            chapter_id=self.chapter.id, order=9, english_text="Go", korean_text="가")])
        db.session.flush()
        self.study(StoryProgress, "story_id", second.id, 0, 1)
        self.assertEqual(
            continue_learning(self.student)["url"],
            f"/story/chapter/{self.chapter.id}/practice/2",
        )

    def test_passed_lesson_leads_to_the_next_lesson_of_the_grade(self):
        following = Level(name="Village 2 문구점", category="VOCA")
        db.session.add(following)
        db.session.flush()
        word = self.add_word("pencil", level=following)
        self.study(UserProgress, "vocabulary_id", self.word_id(), 2, 1)
        db.session.add(Certification(
            user_id=self.student.id, level_id=self.level.id, passed=True, score=90,
        ))
        db.session.commit()
        card = continue_learning(self.student)
        self.assertEqual(card["url"], f"/voca/level/{following.id}/practice/word/{word.id}")
        self.assertEqual(card["title"], "VOCA 1학년 2과 문구점")

    def test_latest_subject_wins_and_deleted_lessons_are_skipped(self):
        self.add_word("older", 1, 30)
        story = Story.query.filter_by(chapter_id=self.chapter.id).first()
        self.study(StoryProgress, "story_id", story.id, 1, 20)
        self.assertIn("/story/", continue_learning(self.student)["url"])
        db.session.add(VillageProgress(
            user_id=self.student.id, village_number=11, lesson_number=3,
            last_studied_at=datetime.utcnow() - timedelta(minutes=10),
        ))
        db.session.commit()
        card = continue_learning(self.student)
        self.assertEqual(card["url"], "/village/11/talk/3")
        self.assertEqual(card["title"], "Village 3학년 3과 동물원")
        removed = Level(
            name="Village 2 문구점", category="VOCA", description="", deleted_at=datetime.utcnow()
        )
        db.session.add(removed)
        db.session.flush()
        self.add_word("gone", 1, 1, removed)
        self.assertEqual(continue_learning(self.student)["url"], "/village/11/talk/3")

    def test_viewing_home_saves_nothing_and_never_shows_another_student(self):
        self.study(UserProgress, "vocabulary_id", self.word_id(), 1, 1)
        self.assertIsNone(continue_learning(self.other_student))
        before = (UserProgress.query.count(), LearningRecord.query.count())
        self.sign_in(self.student)
        self.home()
        self.assertEqual((UserProgress.query.count(), LearningRecord.query.count()), before)

    def test_grade_without_voca_starts_with_story_or_nothing(self):
        self.assertIsNone(first_lesson(self.student, 6))
        self.chapter.grade = 6
        db.session.commit()
        self.assertIn("/story/", first_lesson(self.student, 6)["url"])

    def test_invalid_grade_is_rejected(self):
        self.sign_in(self.student)
        self.assertEqual(self.client.get("/?grade=9").status_code, 400)

    def test_only_the_top_admin_sees_admin_menus(self):
        for account, expected in ((self.student, False), (self.teacher, False), (self.admin, True)):
            self.sign_in(account)
            html = self.home()
            for path in ("/notices/new", "/admin/"):
                with self.subTest(user=account.username, path=path):
                    self.assertEqual(f'href="{path}"' in html, expected)
