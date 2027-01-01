"""Discoverable management entry points; menus never grant extra authority."""


from support import school as fixtures
from support.html import Elements

from app.extensions import db


class ManagementNavigationTests(fixtures.SchoolFixture):

    def links(self, html, css_class):
        return [attrs for tag, attrs in Elements(html).tags if tag == "a"
                and css_class in attrs.get("class", "").split()]

    def test_admin_has_clear_entry_on_home_profile_and_legacy_dashboard(self):
        self.sign_in(self.admin)
        for path in ("/", "/auth/profile", "/admin/"):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                html = response.get_data(as_text=True)
                self.assertIn('aria-label="관리 페이지 바로가기"', html)
                self.assertIn("전체 관리 페이지", html)
                self.assertEqual(self.links(html, "account-management-button")[0]["href"], "/school/")
                self.assertTrue(self.links(html, "account-management-link"))

    def test_master_and_teacher_receive_their_own_management_label(self):
        for account, label in ((self.master, "교회 관리"), (self.teacher, "담당 학생 관리")):
            self.sign_in(account)
            for path in ("/", "/auth/profile"):
                with self.subTest(role=label, path=path):
                    html = self.client.get(path).get_data(as_text=True)
                    self.assertIn(label + " 페이지", html)
                    self.assertEqual(self.links(html, "account-management-button")[0]["href"], "/school/")
                    self.assertNotIn("전체 관리 페이지", html)

    def test_students_and_guests_do_not_receive_staff_navigation(self):
        self.sign_in(self.student)
        for path in ("/", "/auth/profile"):
            html = self.client.get(path).get_data(as_text=True)
            self.assertFalse(self.links(html, "account-management-button"))
            self.assertFalse(self.links(html, "account-management-link"))
            self.assertFalse(self.links(html, "account-management-shortcut"))
        self.assertEqual(self.client.get("/school/").status_code, 403)
        html = self.app.test_client().get("/auth/login").get_data(as_text=True)
        self.assertFalse(self.links(html, "account-management-button"))

    def test_mobile_shortcut_exists_outside_the_collapsed_navigation(self):
        self.sign_in(self.admin)
        html = self.client.get("/auth/profile").get_data(as_text=True)
        shortcut = self.links(html, "account-management-shortcut")
        self.assertEqual(shortcut[0]["href"], "/school/")
        self.assertIn("phone-only", shortcut[0]["class"])
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertEqual(self.links(html, "account-management-shortcut")[0]["href"], "/school/")
        # Content and member administration keeps the earlier frame with a collapsed menu.
        html = self.client.get("/admin/").get_data(as_text=True)
        shortcut = self.links(html, "account-management-shortcut")
        self.assertEqual(shortcut[0]["href"], "/school/")
        self.assertLess(html.index('class="account-management-shortcut'), html.index('id="navbarNav"'))

    def test_legacy_dashboard_leads_to_current_church_and_student_tabs(self):
        self.sign_in(self.admin)
        html = self.client.get("/admin/").get_data(as_text=True)
        self.assertIn('href="/school/?tab=organizations"', html)
        self.assertIn('href="/school/?tab=students"', html)
        self.assertNotIn('href="#" class="btn btn-primary">시스템 설정', html)

    def test_legacy_lower_admin_does_not_gain_global_management(self):
        account = fixtures.user("legacy-admin-b-navigation")
        account.is_admin, account.admin_type = True, "B"
        db.session.commit()
        self.sign_in(account)
        html = self.client.get("/auth/profile").get_data(as_text=True)
        self.assertFalse(self.links(html, "account-management-button"))
        self.assertNotIn('href="/school/"', html)
        self.assertEqual(self.client.get("/school/").status_code, 403)

    def test_teacher_entry_still_cannot_open_other_church_or_admin_tabs(self):
        self.sign_in(self.teacher)
        self.assertEqual(self.client.get("/school/?tab=organizations").status_code, 403)
        self.assertEqual(self.client.get("/school/?tab=teachers").status_code, 403)
