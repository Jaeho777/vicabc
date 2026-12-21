"""School accounts regression tests against isolated synthetic data."""

from flask import g
from support import school as fixtures
from support.school import user

from app.extensions import db
from app.models import (
    User,
)
from app.models.school import (
    Membership,
)
from app.services.school_accounts import (
    set_teacher_limit,
)


class SchoolAccountsTests(fixtures.SchoolFixture):
    def test_teacher_only_reads_assigned_students_even_with_same_church_name(self):
        self.sign_in(self.teacher)
        self.assertEqual(
            self.client.get(f"/school/students/{self.student.id}").status_code, 200
        )
        self.assertEqual(
            self.client.get(f"/school/students/{self.other_student.id}").status_code,
            404,
        )
        self.assertEqual(
            self.client.get(
                f"/school/students/{self.other_student.id}/history"
            ).status_code,
            404,
        )

    def test_missing_student_fields_are_rejected_by_real_endpoint(self):
        before = User.query.count()
        for fields in (
            {},
            {"grade": "초등:1"},
            {"grade": "초등:7", "phone": "01000000000"},
            {"grade": "초등:1", "phone": "<script>"},
        ):
            response = self.client.post(
                "/school/accounts",
                data={
                    "csrf_token": "school-test-csrf",
                    "username": "missing-fields",
                    "full_name": "입력 누락",
                    "password": "2468",
                    **fields,
                },
            )
            self.assertEqual(response.status_code, 400)
        self.assertEqual(User.query.count(), before)

    def test_teacher_dashboard_only_contains_assigned_students_and_no_other_tabs(self):
        self.sign_in(self.teacher)
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertIn("학생 하나", html)
        self.assertNotIn("학생 둘", html)
        self.assertNotIn('aria-label="학생 관리 메뉴"', html)
        for tab in ("teachers", "settings"):
            self.assertEqual(self.client.get(f"/school/?tab={tab}").status_code, 403)

    def test_account_editors_register_new_accounts_even_from_old_bookmarks(self):
        for tab in ("students", "teachers"):
            for old_mode in ("new", "link", "search"):
                html = self.client.get(f"/school/?tab={tab}&form={old_mode}").get_data(
                    as_text=True
                )
                self.assertIn('id="account-editor"', html)
                self.assertNotIn('name="q"', html)
                self.assertIn("등록", html)
                self.assertIn('name="password"', html)
                self.assertIn('name="full_name"', html)

    def test_duplicate_username_rejected_and_no_extra_seat_used(self):
        before = Membership.query.count()
        response = self.post(
            "/school/accounts",
            username="student-one",
            full_name="중복",
            password="1234",
            role="student",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Membership.query.count(), before)

    def test_teacher_link_assigns_student_to_self_not_submitted_teacher(self):
        self.sign_in(self.teacher)
        registered = user("auto-student")
        db.session.commit()
        response = self.post(
            "/school/accounts",
            username=registered.username,
            existing="1",
            role="student",
            teacher_id=self.other_teacher.id,
        )
        self.assertEqual(response.status_code, 303)
        member = Membership.query.filter_by(user_id=registered.id).one()
        self.assertEqual(member.teacher_id, self.teacher.id)

    def test_per_teacher_quota_and_organization_quota_on_registered_link(self):
        registered = user("too-many")
        db.session.commit()
        set_teacher_limit(self.master, self.org.id, self.teacher.id, 1)
        db.session.commit()
        self.sign_in(self.teacher)
        self.assertEqual(
            self.post(
                "/school/accounts",
                username=registered.username,
                existing="1",
                role="student",
            ).status_code,
            400,
        )
        self.sign_in(self.master)
        self.org.student_limit = 2
        db.session.commit()
        self.assertEqual(
            self.post(
                "/school/accounts",
                username=registered.username,
                existing="1",
                role="student",
            ).status_code,
            400,
        )
        self.assertIsNone(Membership.query.filter_by(user_id=registered.id).first())

    def test_teacher_quota_cannot_be_reduced_below_current_assignment(self):
        self.assertEqual(
            self.post(
                "/school/teacher-limit", teacher_id=self.teacher.id, limit=0
            ).status_code,
            400,
        )
        self.assertEqual(
            Membership.query.filter_by(user_id=self.teacher.id).one().student_limit, 15
        )

    def test_master_reassigns_but_teacher_cannot(self):
        self.assertEqual(
            self.post(
                "/school/assign",
                student_id=self.student.id,
                teacher_id=self.other_teacher.id,
            ).status_code,
            200,
        )
        self.assertEqual(
            Membership.query.filter_by(user_id=self.student.id).one().teacher_id,
            self.other_teacher.id,
        )
        self.sign_in(self.teacher)
        self.assertEqual(
            self.post(
                "/school/assign", student_id=self.student.id, teacher_id=self.teacher.id
            ).status_code,
            403,
        )

    def test_cross_organization_assignment_rejected_and_link_uses_own_org(self):
        self.assertEqual(
            self.post(
                "/school/assign",
                student_id=self.student.id,
                teacher_id=self.other_master.id,
            ).status_code,
            400,
        )
        self.sign_in(self.teacher)
        registered = user("own-org-only")
        db.session.commit()
        response = self.post(
            "/school/accounts",
            organization_id=self.other_org.id,
            username=registered.username,
            existing="1",
            role="student",
        )
        self.assertEqual(response.status_code, 303)
        self.assertEqual(
            Membership.query.filter_by(user_id=registered.id).one().organization_id,
            self.org.id,
        )

    def test_only_admin_can_designate_master(self):
        self.assertEqual(
            self.post(
                "/school/organizations",
                name="새 소속",
                kind="group",
                plan="class1",
                master_username=self.student.username,
            ).status_code,
            403,
        )

    def test_teacher_can_reset_only_assigned_student_and_old_session_is_revoked(self):
        other_client = self.app.test_client()
        self.sign_in(self.student, other_client)
        self.sign_in(self.teacher)
        self.assertEqual(
            self.post(
                f"/school/students/{self.other_student.id}/password", password="9999"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.post(
                f"/school/students/{self.student.id}/password", password="9999"
            ).status_code,
            303,
        )
        g.pop("_login_user", None)
        self.assertEqual(other_client.get("/auth/profile").status_code, 302)
        self.assertTrue(db.session.get(User, self.student.id).check_password("9999"))
