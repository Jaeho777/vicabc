"""Direct registration and unified labels, never fabricated exam passes."""

from pathlib import Path

from flask import g
from support import school as fixtures
from support.curriculum import curriculum
from support.html import Elements

from app.extensions import db
from app.models import User
from app.models.certification import Certification
from app.models.school import (
    LearningScope,
    Membership,
    SchoolAudit,
    StudentAcademicYear,
)
from app.models.village_course_attempt import VillageCourseAttempt
from app.services.grade_curriculum import grade_learning_map


class SchoolRegistrationTests(fixtures.SchoolFixture):
    def register(self, **changes):
        fields = {
            "csrf_token": "school-test-csrf",
            "role": "student",
            "username": "new-student-1124",
            "full_name": "추가 학생",
            "password": "2468",
            "grade": "초등:2",
            "phone": "010-0000-1234",
            "parent_phone": "010-0000-5678",
        }
        fields.update(changes)
        return self.client.post("/school/accounts", data=fields)

    def test_teacher_form_is_registration_with_all_basic_fields(self):
        self.sign_in(self.teacher)
        for old_mode in ("new", "search", "link"):
            response = self.client.get(f"/school/?form={old_mode}")
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            self.assertIn("학생 등록", html)
            self.assertNotIn("학생 아이디 검색", html)
            self.assertNotIn('name="q"', html)
            for field in (
                "full_name",
                "username",
                "password",
                "grade",
                "phone",
                "parent_phone",
            ):
                self.assertIn(f'name="{field}"', html)
            self.assertNotIn('name="teacher_id"', html)

    def test_master_teacher_form_creates_new_credentials_not_search(self):
        html = self.client.get("/school/?tab=teachers&form=new").get_data(as_text=True)
        self.assertIn("교사 등록", html)
        self.assertNotIn("가입 아이디", html)
        self.assertNotIn('name="q"', html)
        self.assertIn('name="password"', html)

    def test_admin_owner_search_is_inside_owner_fieldset_before_selection(self):
        self.sign_in(self.admin)
        html = self.client.get("/school/?tab=organizations&setup=1").get_data(
            as_text=True
        )
        start = html.index('<fieldset class="school-owner-picker">')
        end = html.index("</fieldset>", start)
        fieldset = html[start:end]
        self.assertLess(
            fieldset.index("교회 총관리자"), fieldset.index('id="church-owner-query"')
        )
        self.assertLess(
            fieldset.index('id="church-owner-query"'),
            fieldset.index('name="master_username"'),
        )
        inputs = Elements(html).tags
        search = next(
            attrs
            for tag, attrs in inputs
            if tag == "input" and attrs.get("id") == "church-owner-query"
        )
        self.assertEqual(search["form"], "church-owner-search")
        self.assertNotIn('name="password"', html)

    def test_admin_owner_search_preserves_draft_fields_without_password_token(self):
        self.sign_in(self.admin)
        registered = fixtures.user("owner-1124")
        db.session.commit()
        html = self.client.get(
            "/school/?tab=organizations&setup=1&owner_q=owner&draft_name=새교회&draft_plan=class2"
        ).get_data(as_text=True)
        self.assertIn(f'value="{registered.username}"', html)
        self.assertIn('value="새교회"', html)
        self.assertIn('value="class2"', html)

    def test_teacher_registration_saves_contacts_hash_scope_and_grade_baseline(self):
        self.sign_in(self.teacher)
        response = self.register(
            teacher_id=str(self.other_teacher.id),
            organization_id=str(self.other_org.id),
        )
        self.assertEqual(response.status_code, 303)
        student = User.query.filter_by(username="new-student-1124").one()
        self.assertEqual(
            (student.full_name, student.education_level, student.grade),
            ("추가 학생", "초등", 2),
        )
        self.assertEqual(
            (student.phone, student.parent_phone), ("01000001234", "01000005678")
        )
        self.assertTrue(student.check_password("2468"))
        self.assertNotEqual(student.password_hash, "2468")
        member = Membership.query.filter_by(user_id=student.id).one()
        self.assertEqual(
            (member.role, member.teacher_id, member.organization_id),
            ("student", self.teacher.id, self.org.id),
        )
        self.assertIsNotNone(db.session.get(LearningScope, student.id))
        self.assertIsNotNone(db.session.get(StudentAcademicYear, student.id))
        html = self.client.get(response.location).get_data(as_text=True)
        self.assertNotIn('value="2468"', html)

    def test_master_registers_teacher_and_only_hash_is_stored(self):
        self.org.teacher_limit = 3
        db.session.commit()
        response = self.register(
            role="teacher",
            username="NEW-TEACHER",
            password="teacher-1124-password",
            full_name="새 교사",
            phone="010-0000-9000",
        )
        self.assertEqual(response.status_code, 303)
        teacher = User.query.filter_by(username="new-teacher").one()
        self.assertTrue(teacher.check_password("teacher-1124-password"))
        self.assertEqual(teacher.phone, "01000009000")
        self.assertEqual(
            Membership.query.filter_by(user_id=teacher.id).one().role, "teacher"
        )
        self.assertFalse(teacher.is_admin)
        self.assertNotIn(
            "teacher-1124-password",
            self.client.get(response.location).get_data(as_text=True),
        )

    def test_created_student_can_really_log_in(self):
        self.sign_in(self.teacher)
        self.assertEqual(self.register().status_code, 303)
        client = self.app.test_client()
        g.pop("_login_user", None)
        with client.session_transaction() as session:
            session["auth_csrf"] = "auth-1124"
        response = client.post(
            "/auth/login",
            data={
                "username": "new-student-1124",
                "password": "2468",
                "csrf_token": "auth-1124",
            },
        )
        self.assertEqual(response.status_code, 302)
        with client.session_transaction() as session:
            self.assertEqual(
                int(session["_user_id"]),
                User.query.filter_by(username="new-student-1124").one().id,
            )

    def test_registration_requires_csrf_and_student_cannot_register(self):
        self.sign_in(self.teacher)
        self.assertEqual(self.register(csrf_token="wrong").status_code, 400)
        self.sign_in(self.student)
        self.assertEqual(self.register().status_code, 403)
        self.assertIsNone(User.query.filter_by(username="new-student-1124").first())

    def test_teacher_cannot_create_teacher_or_master(self):
        self.sign_in(self.teacher)
        for account_role in ("teacher", "master", "admin"):
            self.assertEqual(self.register(role=account_role).status_code, 403)

    def test_required_student_fields_are_atomic_and_password_not_reflected(self):
        self.sign_in(self.teacher)
        before = (
            User.query.count(),
            Membership.query.count(),
            SchoolAudit.query.count(),
            self.org.revision,
        )
        for field in (
            "username",
            "full_name",
            "password",
            "grade",
            "phone",
            "parent_phone",
        ):
            response = self.register(**{field: ""})
            self.assertEqual(response.status_code, 400, field)
            db.session.refresh(self.org)
            self.assertEqual(
                (
                    User.query.count(),
                    Membership.query.count(),
                    SchoolAudit.query.count(),
                    self.org.revision,
                ),
                before,
            )
            self.assertNotIn('value="2468"', response.get_data(as_text=True))

    def test_invalid_contact_or_grade_rolls_back_everything(self):
        self.sign_in(self.teacher)
        for fields in (
            {"phone": "123"},
            {"parent_phone": "010\n12345678"},
            {"parent_phone": "<script>"},
            {"grade": "초등:7"},
        ):
            self.assertEqual(self.register(**fields).status_code, 400)
            self.assertIsNone(User.query.filter_by(username="new-student-1124").first())

    def test_global_duplicate_does_not_overwrite_existing_user(self):
        self.sign_in(self.teacher)
        original = (
            self.student.full_name,
            self.student.password_hash,
            self.student.phone,
        )
        response = self.register(username="STUDENT-ONE")
        self.assertEqual(response.status_code, 400)
        self.assertIn("이미 사용 중인 아이디", response.get_data(as_text=True))
        db.session.refresh(self.student)
        self.assertEqual(
            (self.student.full_name, self.student.password_hash, self.student.phone),
            original,
        )

    def test_password_is_empty_on_validation_error_but_safe_fields_remain(self):
        self.sign_in(self.teacher)
        response = self.register(
            full_name='<img src=x onerror="alert(1)">',
            parent_phone="invalid",
            password="secret-1124",
        )
        html = response.get_data(as_text=True)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn("secret-1124", html)
        self.assertNotIn('<img src=x onerror="alert(1)">', html)
        self.assertIn("&lt;img", html)
        self.assertIn('value="new-student-1124"', html)

    def test_registration_respects_teacher_and_church_quotas(self):
        self.sign_in(self.teacher)
        teacher_member = Membership.query.filter_by(user_id=self.teacher.id).one()
        teacher_member.student_limit = 1
        db.session.commit()
        self.assertEqual(self.register().status_code, 400)
        self.assertIsNone(User.query.filter_by(username="new-student-1124").first())
        teacher_member.student_limit = 15
        self.org.student_limit = 2
        db.session.commit()
        self.assertEqual(self.register().status_code, 400)

    def test_status_labels_unify_without_changing_original_states(self):
        entries = curriculum()
        completed = {("voca", f"5:{n}") for n in range(1, 9)}
        viewed = {("village", f"5:{n}") for n in range(1, 13)}
        learning = {("voca", "6:1"), ("village", "6:1")}
        before = [dict(e) for e in entries]
        report = grade_learning_map(
            entries, completed | viewed | learning, completed, {}, 2
        )
        self.assertEqual(entries, before)
        for area, original_state in zip(report["areas"][:2], ("complete", "viewed")):
            self.assertEqual(area["stages"][0]["state"], original_state)
            self.assertEqual(area["stages"][0]["state_label"], "인증완료")
            self.assertEqual(area["stages"][1]["state_label"], "학습중")
            self.assertEqual(area["certification_label"], "2학년 1과")
            self.assertEqual(area["learning_caption"], "학습중")

    def test_rendered_student_home_and_detail_have_no_old_status_words(self):
        from app.services.school_activity import preserve_completion

        preserve_completion(self.student.id, "voca", str(self.word.id))
        db.session.commit()
        passed_before = Certification.query.count()
        attempts_before = VillageCourseAttempt.query.count()
        self.sign_in(self.student)
        for path, done in (
            ("/", "1과 인증"), ("/auth/profile", "1과 인증"),
            (f"/school/students/{self.student.id}", "인증완료"),
        ):
            html = self.client.get(path).get_data(as_text=True)
            self.assertIn(done, html)
            for old in ("학습 완료", "학습완료", "열람 완료", "열람완료", "학습 중"):
                self.assertNotIn(old, html)
        self.assertEqual(Certification.query.count(), passed_before)
        self.assertEqual(VillageCourseAttempt.query.count(), attempts_before)

    def test_student_template_sources_do_not_reintroduce_old_status_labels(self):
        root = Path(__file__).resolve().parents[1] / "app/templates"
        # Inspect the actual current student templates, not server-only retired
        # files or binary macOS ._ metadata left by earlier uploads.
        active = (
            "school/activity.html",
            "voca/index.html",
            "voca/voca_level_words.html",
            "voca/practice_word.html",
            "story/index.html",
            "story/semester_chapters.html",
            "story/chapter_stories.html",
            "story/practice_story.html",
        )
        for name in active:
            text = (root / name).read_text(encoding="utf-8")
            for old in ("학습 완료", "학습완료", "열람 완료", "열람완료", "학습 중"):
                self.assertNotIn(old, text, name)
