"""Sign-up, my page, records, ranking and maths screens keep their behaviour."""

import re
from datetime import datetime

from support import school as fixtures

from app.extensions import db
from app.models.school import LearningRecord
from app.models.user import User
from app.models.user_progress import UserProgress
from app.services.math_exam_data import get_math_exams


class SignUpTests(fixtures.SchoolFixture):
    def register(self, **changes):
        client = self.app.test_client()
        with client.session_transaction() as session:
            session["auth_csrf"] = "signup-token"
        fixtures.g.pop("_login_user", None)
        data = {
            "csrf_token": "signup-token", "username": "new-student", "password": "pw-1234",
            "confirm_password": "pw-1234", "full_name": "새 학생", "gender": "여성", "age": "9",
            "grade": "3", "church": "예시교회", "parent_phone": "010-1234-5678",
            "security_question": "좋아하는 음식은?", "security_answer": "비밀답", "agree": "1",
        }
        return client.post("/auth/register", data={**data, **changes})

    def test_a_mistake_keeps_typed_values_but_never_the_passwords(self):
        for changes, status in (
            ({"confirm_password": "other-1"}, 400), ({"age": "아홉"}, 400),
            ({"grade": "99"}, 400), ({"username": self.student.username}, 409),
        ):
            with self.subTest(changes=changes):
                response = self.register(**changes)
                html = response.get_data(as_text=True)
                self.assertEqual(response.status_code, status)
                self.assertIn('value="예시교회"', html)
                self.assertIn('value="010-1234-5678"', html)
                self.assertIn('role="alert"', html)
                self.assertNotIn("pw-1234", html)
                self.assertNotIn("other-1", html)
        self.assertIsNone(User.query.filter_by(username="new-student").first())

    def test_privacy_notice_is_shown_and_agreement_is_required(self):
        page = self.app.test_client().get("/auth/register").get_data(as_text=True)
        self.assertIn('data-open="privacy"', page)
        self.assertIn('data-needs="agree" disabled>회원가입', page)
        self.assertIn('<dialog class="dialog policy" id="privacy"', page)
        self.assertIn("vicschool300@gmail.com", page)
        response = self.register(agree="")
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("동의해야 가입할 수 있어요.</p>", html)
        self.assertIn('value="예시교회"', html)
        self.assertIsNone(User.query.filter_by(username="new-student").first())

    def test_a_complete_form_creates_one_student(self):
        self.assertEqual(self.register().status_code, 302)
        user = User.query.filter_by(username="new-student").one()
        self.assertEqual((user.grade, user.church), (3, "예시교회"))
        self.assertTrue(user.check_password("pw-1234"))


class MyPageTests(fixtures.SchoolFixture):
    def test_wrong_current_password_is_explained_on_my_page(self):
        self.sign_in(self.student)
        response = self.post(
            "/school/password", current_password="wrong-one", password="new-pass-1"
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertIn("비밀번호 변경", html)
        self.assertIn('role="alert"', html)
        self.assertNotIn("new-pass-1", html)
        db.session.refresh(self.student)
        self.assertTrue(self.student.check_password("1234"))

    def test_records_show_grade_and_lesson_without_changing_the_saved_course(self):
        for domain, stage in (
            ("voca", "Village 6 사람들"), ("village", "Village 9"), ("story", "1학년 이야기 1"),
            ("village", "예전 과정"),
        ):
            db.session.add(LearningRecord(
                user_id=self.student.id, domain=domain, content_key="1", stage=stage,
                item_number=1, action="viewed",
            ))
        db.session.commit()
        self.sign_in(self.student)
        html = self.client.get(f"/school/students/{self.student.id}/history").get_data(as_text=True)
        for course in ("2학년 2과", "3학년 1과", "1학년 이야기 1", "예전 과정"):
            self.assertIn(f">{course}</td>", html)
        self.assertEqual(LearningRecord.query.filter_by(stage="Village 9").count(), 1)

    def test_my_page_links_learning_records_and_staff_keep_login_records(self):
        self.sign_in(self.student)
        history = f"/school/students/{self.student.id}/history"
        for path in ("/auth/profile", history):
            self.assertNotIn("kind=login", self.client.get(path).get_data(as_text=True))
        self.assertIn(f'href="{history}"', self.client.get("/auth/profile").get_data(as_text=True))
        self.sign_in(self.teacher)
        detail = self.client.get(f"/school/students/{self.student.id}").get_data(as_text=True)
        self.assertIn(f"{history}?kind=login", detail)
        self.assertEqual(self.client.get(f"{history}?kind=login").status_code, 200)

    def test_ranking_marks_only_the_viewer(self):
        for user in (self.student, self.other_student):
            db.session.add(UserProgress(
                user_id=user.id, vocabulary_id=self.word.id, study_count=1, total_score=90,
                last_studied_at=datetime.utcnow(),
            ))
        db.session.commit()
        self.sign_in(self.student)
        html = self.client.get("/ranking").get_data(as_text=True)
        self.assertIn(self.student.full_name + " (나)", html)
        self.assertIn(self.other_student.full_name, html)
        self.assertNotIn(self.other_student.full_name + " (나)", html)


class MathTests(fixtures.SchoolFixture):
    def test_every_question_is_shown_and_graded_on_the_server(self):
        self.sign_in(self.student)
        for exam in get_math_exams():
            url = "/exam/math/" + exam["id"]
            html = self.client.get(url).get_data(as_text=True)
            names = set(re.findall(r'<input type="radio" name="([^"]+)"', html))
            self.assertEqual(names, {question["id"] for question in exam["questions"]})
            answers = {question["id"]: question["answer"] for question in exam["questions"]}
            wrong = {**answers, **dict.fromkeys(list(answers)[:5], "9")}
            for sent, right in ((answers, 20), (wrong, 15), ({}, 0)):
                html = self.client.post(url, data=sent).get_data(as_text=True)
                self.assertEqual(html.count('class="badge pass"'), right)
                self.assertEqual(html.count('class="badge no"'), 20 - right)
                self.assertIn("통과했어요." if right == 20 else "조금 더 연습해 봐요.", html)

    def test_workbook_pages_stop_at_the_real_first_and_last_page(self):
        self.sign_in(self.student)
        for exam in get_math_exams():
            last = exam["workbook"]["page_count"]
            url = f"/exam/math/{exam['id']}/workbook/"
            for page, status in ((0, 404), (1, 200), (last, 200), (last + 1, 404)):
                self.assertEqual(self.client.get(url + str(page)).status_code, status)
