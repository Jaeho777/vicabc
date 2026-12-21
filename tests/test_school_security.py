"""School security regression tests against isolated synthetic data."""

from datetime import datetime, timedelta

from flask import g
from support import school as fixtures
from support.school import user

from app.extensions import db
from app.models import (
    User,
)
from app.models.school import (
    LearningRecord,
    LearningScope,
    LoginRecord,
    Membership,
    TeacherApplication,
)
from app.services.school_activity import summary


class SchoolSecurityTests(fixtures.SchoolFixture):
    def test_master_profile_shows_actual_capacity_and_teacher_password_is_absent(self):
        html = self.client.get("/auth/profile").get_data(as_text=True)
        self.assertIn("교회 1 인원 현황", html)
        compact = "".join(html.split())
        self.assertIn("3<small>명", compact)
        self.assertIn("일반교사등록한도2명", compact)
        self.assertIn("2<small>/15명", compact)
        self.assertNotIn("teacher-one-password", html)
        self.assertNotIn(self.teacher.password_hash, html)

    def test_teacher_has_ppt_action_but_no_upload_privilege(self):
        self.sign_in(self.teacher)
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertIn("수업자료·PPT 보기", html)
        self.assertEqual(self.client.get("/notices").status_code, 200)
        self.assertEqual(self.client.get("/notices/new").status_code, 403)

    def test_school_writes_require_csrf(self):
        before = User.query.count()
        response = self.client.post(
            "/school/accounts",
            data={
                "role": "student",
                "username": "csrf-test",
                "full_name": "위조",
                "password": "1234",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.query.count(), before)

    def test_linked_students_keep_existing_grade_contact_and_password(self):
        account = user("previous-student")
        account.grade, account.phone, account.education_level = 6, "01000001111", "초등"
        original = account.password_hash
        db.session.commit()
        response = self.post(
            "/school/accounts",
            username=account.username,
            existing="1",
            role="student",
            grade="고등:3",
            phone="01099999999",
            password="fake",
        )
        self.assertEqual(response.status_code, 303)
        db.session.refresh(account)
        self.assertEqual(
            (account.grade, account.phone, account.password_hash),
            (6, "01000001111", original),
        )

    def test_contacts_and_latest_login_do_not_leak_to_another_teacher(self):
        self.other_student.phone = "01012349999"
        db.session.commit()
        self.sign_in(self.teacher)
        self.assertEqual(
            self.client.get(f"/school/students/{self.other_student.id}").status_code,
            404,
        )
        self.assertNotIn(
            "01012349999", self.client.get("/school/").get_data(as_text=True)
        )

    def test_church_master_links_registered_teacher_without_changing_password(self):
        self.org.teacher_limit = 3
        registered = user("new-church-teacher")
        original_hash = registered.password_hash
        db.session.commit()
        response = self.post(
            "/school/accounts",
            role="teacher",
            username=registered.username,
            existing="1",
        )
        self.assertEqual(response.status_code, 303)
        member = Membership.query.filter_by(user_id=registered.id).one()
        self.assertEqual(
            (member.role, member.organization_id), ("teacher", self.org.id)
        )
        self.assertEqual(registered.password_hash, original_hash)
        self.assertFalse(registered.is_admin)

    def test_create_new_teacher_account_does_not_expose_password(self):
        self.org.teacher_limit = 3
        db.session.commit()
        before = User.query.count()
        response = self.post(
            "/school/accounts",
            role="teacher",
            username="teacher-three",
            full_name="추가 교사",
            password="not-retained-strong-password",
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(User.query.count(), before + 1)
        self.assertNotIn(
            "not-retained-strong-password", response.get_data(as_text=True)
        )

    def test_legacy_link_failure_returns_registration_without_password_value(self):
        response = self.post(
            "/school/accounts", role="student", username="missing-account", existing="1"
        )
        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        self.assertNotIn('name="q"', html)
        self.assertIn('value="missing-account"', html)
        self.assertIn('name="password"', html)

    def test_link_response_never_contains_registered_password_or_changes_it(self):
        registered = user("new-student")
        original = registered.password_hash
        db.session.commit()
        before = User.query.count()
        response = self.post(
            "/school/accounts", username="new-student", role="student", existing="1"
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(User.query.count(), before)
        self.assertEqual(registered.password_hash, original)
        self.assertNotIn(original, response.get_data(as_text=True))
        self.assertNotIn(original, self.client.get("/school/").get_data(as_text=True))
        self.assertTrue(response.cache_control.no_store)

    def test_existing_student_keeps_password_and_learning_identity(self):
        old = user("existing-one")
        original_hash = old.password_hash
        db.session.commit()
        response = self.post(
            "/school/accounts", username=old.username, role="student", existing="1"
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(db.session.get(User, old.id).password_hash, original_hash)
        self.assertIsNotNone(db.session.get(LearningScope, old.id))

    def test_teacher_signup_requires_admin_approval_and_no_automatic_privileges(self):
        with self.client.session_transaction() as session:
            session.clear()
            session["auth_csrf"] = "apply-token"
        g.pop("_login_user", None)
        response = self.client.post(
            "/school/apply",
            data={
                "csrf_token": "apply-token",
                "username": "applicant-one",
                "full_name": "새 교사",
                "organization_name": "개인 교실",
                "kind": "individual",
                "password": "teacher-signup-password",
            },
        )
        self.assertEqual(response.status_code, 303)
        account = User.query.filter_by(username="applicant-one").one()
        self.assertFalse(account.is_admin)
        self.assertIsNone(Membership.query.filter_by(user_id=account.id).first())
        self.assertFalse(
            TeacherApplication.query.filter_by(user_id=account.id).one().approved
        )

    def test_reset_password_bypass_is_closed(self):
        original = self.student.password_hash
        response = self.client.post(
            "/auth/forgot-password",
            data={
                "step": "reset_password",
                "username": self.student.username,
                "new_password": "hacked",
                "confirm_password": "hacked",
            },
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(db.session.get(User, self.student.id).password_hash, original)

    def test_master_cannot_reset_teacher_password(self):
        original = self.teacher.password_hash
        self.assertEqual(
            self.post(
                f"/school/students/{self.teacher.id}/password", password="9999"
            ).status_code,
            403,
        )
        self.assertEqual(db.session.get(User, self.teacher.id).password_hash, original)

    def test_self_password_change_requires_current_password(self):
        self.sign_in(self.student)
        self.assertEqual(
            self.post(
                "/school/password", current_password="wrong", password="9999"
            ).status_code,
            400,
        )
        self.assertEqual(
            self.post(
                "/school/password", current_password="1234", password="9999"
            ).status_code,
            303,
        )
        g.pop("_login_user", None)
        self.assertEqual(self.client.get("/auth/profile").status_code, 200)

    def test_real_login_records_success_and_rejects_external_next_url(self):
        with self.client.session_transaction() as session:
            session.clear()
            session["auth_csrf"] = "login-token"
        g.pop("_login_user", None)
        response = self.client.post(
            "/auth/login?next=https://attacker.invalid/",
            data={
                "csrf_token": "login-token",
                "username": self.student.username,
                "password": "1234",
            },
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")
        self.assertEqual(
            LoginRecord.query.filter_by(user_id=self.student.id).count(), 1
        )

    def test_login_day_count_uses_korean_midnight_and_separates_sessions(self):
        now = datetime(2026, 11, 2, 16)
        self.student.registered_date = now - timedelta(days=10)
        db.session.add_all(
            [
                LoginRecord(
                    user_id=self.student.id, logged_in_at=datetime(2026, 11, 2, 14, 59)
                ),
                LoginRecord(
                    user_id=self.student.id, logged_in_at=datetime(2026, 11, 2, 15, 1)
                ),
                LoginRecord(
                    user_id=self.student.id, logged_in_at=datetime(2026, 11, 2, 15, 2)
                ),
            ]
        )
        db.session.commit()
        report = summary(self.student, 7, now)
        self.assertEqual(report["login_count"], 3)
        self.assertEqual(report["login_days"], 2)
        self.assertAlmostEqual(report["login_rate"], 2 / 7 * 100)

    def test_progress_endpoint_rejects_csrf_invalid_scores_and_missing_content(self):
        self.sign_in(self.student)
        self.assertEqual(
            self.client.post(
                "/voca/save_progress", json={"vocabulary_id": self.word.id}
            ).status_code,
            400,
        )
        for value in (-1, 101, "100", True, float("nan")):
            self.assertEqual(self.save(score=value).status_code, 400)
        self.assertEqual(self.save(vocabulary_id=999999).status_code, 404)
        self.assertEqual(LearningRecord.query.count(), 0)

    def test_real_login_is_throttled_after_five_failures(self):
        with self.client.session_transaction() as session:
            session.clear()
            session["auth_csrf"] = "throttle-test"
        g.pop("_login_user", None)
        data = {
            "csrf_token": "throttle-test",
            "username": self.student.username,
            "password": "incorrect",
        }
        for _ in range(5):
            self.assertEqual(
                self.client.post("/auth/login", data=data).status_code, 200
            )
        blocked = self.client.post("/auth/login", data=data)
        self.assertEqual(blocked.status_code, 429)
        self.assertGreater(int(blocked.headers["Retry-After"]), 0)
        self.assertEqual(LoginRecord.query.count(), 0)

    def test_legacy_privilege_change_is_post_only_and_csrf_protected(self):
        self.sign_in(self.admin)
        url = f"/admin/change_admin/{self.student.id}/A"
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url).status_code, 400)
        self.assertFalse(db.session.get(User, self.student.id).is_admin)

    def test_legacy_admin_endpoint_cannot_create_second_admin_or_remove_only_admin(
        self,
    ):
        self.sign_in(self.admin)
        for target, code in (
            (self.student, "A"),
            (self.admin, "none"),
            (self.admin, "B"),
            (self.teacher, "B"),
            (self.master, "C"),
        ):
            with self.subTest(target=target.username, code=code):
                response = self.post(f"/admin/change_admin/{target.id}/{code}")
                self.assertEqual(response.status_code, 400)
        self.assertEqual(User.query.filter_by(is_admin=True, admin_type="A").count(), 1)
        self.assertFalse(db.session.get(User, self.student.id).is_admin)

    def test_legacy_admin_menu_links_to_scoped_management_not_role_escalation(self):
        self.sign_in(self.admin)
        html = self.client.get("/admin/users").get_data(as_text=True)
        self.assertIn("교회·학생 관리", html)
        self.assertNotIn("/admin/change_admin/", html)

    def test_local_demo_switch_is_not_registered_in_normal_app(self):
        self.assertEqual(self.client.get("/__preview__/student").status_code, 404)
        self.assertEqual(self.client.get("/__preview__/").status_code, 404)
