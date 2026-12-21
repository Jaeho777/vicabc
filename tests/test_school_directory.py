"""School directory regression tests against isolated synthetic data."""

from support import school as fixtures

from app.extensions import db
from app.models import (
    User,
)
from app.models.school import (
    LearningRecord,
    Membership,
    Organization,
    SchoolAudit,
)
from app.services.school_activity import summary


class SchoolDirectoryTests(fixtures.SchoolFixture):
    def test_master_can_read_own_students_but_not_another_organization(self):
        self.assertEqual(
            self.client.get(f"/school/students/{self.student.id}").status_code, 200
        )
        self.sign_in(self.other_master)
        self.assertEqual(
            self.client.get(f"/school/students/{self.student.id}").status_code, 404
        )

    def test_student_only_reads_self_and_cannot_open_management(self):
        self.sign_in(self.student)
        self.assertEqual(
            self.client.get(f"/school/students/{self.student.id}").status_code, 200
        )
        self.assertEqual(
            self.client.get(f"/school/students/{self.other_student.id}").status_code,
            404,
        )
        self.assertEqual(self.client.get("/school/").status_code, 403)

    def test_admin_lands_on_churches_and_master_cannot_access_other_church_list(self):
        self.sign_in(self.admin)
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertNotIn("school-role-guide", html)
        self.assertIn("교회 1", html)
        self.assertIn("교회 2", html)
        self.assertNotIn('name="password"', html)
        self.sign_in(self.master)
        self.assertEqual(self.client.get("/school/?tab=organizations").status_code, 403)

    def test_admin_tabs_only_church_teacher_student_and_settings_bookmarks_redirect(
        self,
    ):
        import re

        self.sign_in(self.admin)
        html = self.client.get("/school/").get_data(as_text=True)
        navigation = re.search(
            r'<nav class="school-section-nav".*?</nav>', html, re.S
        ).group(0)
        self.assertEqual(
            re.findall(r">(교회|교사|학생)</a>", navigation), ["교회", "교사", "학생"]
        )
        self.assertNotIn("설정", navigation)
        response = self.client.get("/school/?tab=settings&setup=1")
        self.assertEqual(response.status_code, 303)
        self.assertIn("tab=organizations", response.location)
        setup = self.client.get(response.location).get_data(as_text=True)
        self.assertIn('id="organization-editor"', setup)

    def test_church_form_error_stays_on_church_tab_and_keeps_name(self):
        self.sign_in(self.admin)
        response = self.post(
            "/school/organizations",
            name="새 교회",
            kind="group",
            plan="class1",
            master_username="unknown-owner",
        )
        self.assertEqual(response.status_code, 400)
        html = response.get_data(as_text=True)
        self.assertIn('id="organization-editor"', html)
        self.assertIn('value="새 교회"', html)
        self.assertIn('aria-current="page">교회</a>', html)

    def test_dashboard_starts_with_roster_and_hides_creation_and_settings(self):
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertIn('aria-current="page">학생</a>', html)
        self.assertIn("학생 하나", html)
        self.assertIn("학생 등록", html)
        self.assertNotIn('id="account-editor"', html)
        self.assertNotIn('name="password"', html)
        self.assertNotIn('name="limit"', html)
        self.assertNotIn("비밀번호 재설정", html)

    def test_dashboard_tabs_separate_teacher_controls(self):
        html = self.client.get("/school/?tab=teachers").get_data(as_text=True)
        self.assertIn('aria-current="page">교사</a>', html)
        self.assertIn("교사 하나", html)
        self.assertIn("한도 변경", html)
        self.assertNotIn("학생 하나", html)
        self.assertNotIn('id="account-editor"', html)
        self.assertNotIn('name="password"', html)
        self.assertEqual(self.client.get("/school/?tab=unknown").status_code, 400)

    def test_admin_defaults_first_organization_only_for_reads(self):
        self.sign_in(self.admin)
        html = self.client.get("/school/?tab=students").get_data(as_text=True)
        self.assertIn("학생 하나", html)
        self.assertNotIn("비밀번호 재설정", html)
        self.assertIn(f"organization_id={self.org.id}", html)
        before = User.query.count()
        response = self.post(
            "/school/accounts",
            username="no-target",
            full_name="대상 없음",
            password="1234",
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(User.query.count(), before)
        selected = self.client.get(
            f"/school/?organization_id={self.other_org.id}"
        ).get_data(as_text=True)
        self.assertNotIn("학생 하나", selected)

    def test_roster_search_attributes_escape_user_content(self):
        self.student.full_name = '<img src=x onerror="alert(1)">'
        db.session.commit()
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertNotIn('<img src=x onerror="alert(1)">', html)
        self.assertIn("&lt;img src=x", html)

    def test_admin_empty_state_is_one_action_not_a_wall_of_forms(self):
        self.sign_in(self.admin)
        Membership.query.delete()
        SchoolAudit.query.delete()
        Organization.query.delete()
        db.session.commit()
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertIn("등록된 교회가 없습니다", html)
        self.assertIn("교회 추가", html)
        self.assertNotIn('name="master_username"', html)
        self.assertNotIn('name="password"', html)
        setup = self.client.get("/school/?tab=organizations&setup=1").get_data(
            as_text=True
        )
        self.assertIn('name="master_username"', setup)
        self.assertIn('id="organization-editor"', setup)

    def test_teacher_cannot_create_teacher_or_master(self):
        self.sign_in(self.teacher)
        for account_role in ("teacher", "master", "admin"):
            response = self.post(
                "/school/accounts",
                username="escalation-test",
                full_name="권한 위조",
                password="secure-password",
                role=account_role,
            )
            self.assertEqual(response.status_code, 403)

    def test_conversation_visit_is_logged_but_not_counted_as_completed(self):
        self.sign_in(self.student)
        response = self.client.post(
            "/village/save_progress",
            json={"village_number": 1, "lesson_number": 2},
            headers={"X-CSRF-Token": "school-test-csrf"},
        )
        self.assertEqual(response.status_code, 200)
        record = LearningRecord.query.one()
        self.assertEqual(record.action, "viewed")
        self.assertFalse(record.completed)
        self.assertIsNone(summary(self.student)["overall"])
        self.assertEqual(summary(self.student)["current_position"].item_number, 2)

    def test_admin_but_not_master_can_reset_teacher_credentials(self):
        self.assertEqual(
            self.post(
                "/school/admin-password",
                username=self.teacher.username,
                password="new-staff-password",
            ).status_code,
            403,
        )
        self.sign_in(self.admin)
        self.assertEqual(
            self.post(
                "/school/admin-password",
                username=self.teacher.username,
                password="new-staff-password",
            ).status_code,
            200,
        )
        self.assertTrue(
            db.session.get(User, self.teacher.id).check_password("new-staff-password")
        )
