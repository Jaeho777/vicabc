"""GET searches must narrow authorized rows, never registration or access scope."""

from unittest import TestCase

from app.extensions import db
import test_school as fixtures
from test_school_1124 import Elements


class RosterSearchTests(TestCase):
    setUp = fixtures.SchoolTests.setUp
    tearDown = fixtures.SchoolTests.tearDown
    sign_in = fixtures.SchoolTests.sign_in

    def search(self, query, tab="students", organization_id=None, **extra):
        response = self.client.get(
            "/school/",
            query_string={
                "tab": tab, "member_q": query,
                "organization_id": organization_id or self.org.id, **extra,
            },
        )
        self.assertEqual(response.status_code, 200)
        return response.get_data(as_text=True)

    def assert_rows(self, html, count):
        self.assertEqual(html.count("data-roster-row"), count)

    def test_student_name_partial_id_and_case_insensitive_id(self):
        for query in ("학생 하나", "ent-one", "STUDENT-ONE"):
            html = self.search(query)
            self.assert_rows(html, 1)
            self.assertIn("검색 결과 1명 / 전체 2명", html)

    def test_student_grade_and_multiple_terms(self):
        for query in ("1학년", "초등1학년", "하나 1학년", "student-one 초등"):
            self.assert_rows(self.search(query), 1)
        self.assert_rows(self.search("하나 2학년"), 0)

    def test_teacher_role_search_includes_master_but_keeps_roles_distinct(self):
        self.assert_rows(self.search("총관리자교사", "teachers"), 1)
        html = self.search("일반교사", "teachers")
        self.assert_rows(html, 2)
        self.assertIn("검색 결과 2명 / 전체 3명", html)

    def test_organization_name_can_filter_its_own_roster(self):
        self.assert_rows(self.search("교회1"), 2)
        self.assert_rows(self.search("교회2"), 0)

    def test_master_cannot_search_other_church_members(self):
        self.assert_rows(self.search(self.other_master.username, "teachers"), 0)
        response = self.client.get("/school/", query_string={
            "tab": "teachers", "organization_id": self.other_org.id,
            "member_q": self.other_master.username,
        })
        # Staff scope comes from their membership, not a forged query parameter.
        self.assertEqual(response.status_code, 200)
        self.assert_rows(response.get_data(as_text=True), 0)
        self.assertIn(f'name="organization_id" value="{self.org.id}"', response.get_data(as_text=True))

    def test_teacher_search_is_limited_to_assigned_students(self):
        self.sign_in(self.teacher)
        html = self.search("student")
        self.assert_rows(html, 1)
        self.assertIn("검색 결과 1명 / 전체 1명", html)
        self.assert_rows(self.search(self.other_student.username), 0)
        self.assertEqual(self.client.get("/school/?tab=teachers&member_q=teacher").status_code, 403)

    def test_clear_link_preserves_roster_and_church_not_query(self):
        html = self.search("missing-account")
        self.assert_rows(html, 0)
        self.assertIn("검색 결과가 없습니다", html)
        links = [attrs["href"] for tag, attrs in Elements(html).tags
                 if tag == "a" and attrs.get("class") == "school-button secondary"]
        self.assertIn(f"/school/?organization_id={self.org.id}&tab=students", links)
        self.assert_rows(self.search(""), 2)

    def test_search_is_a_plain_get_form_and_does_not_filter_assignment_choices(self):
        html = self.search("student-one")
        forms = [attrs for tag, attrs in Elements(html).tags if tag == "form"]
        search = next(attrs for attrs in forms if attrs.get("class") == "school-roster-search")
        self.assertEqual(search["method"], "get")
        self.assertEqual(search["action"], "/school/")
        for teacher in (self.master, self.teacher, self.other_teacher):
            self.assertIn(f'value="{teacher.id}"', html)

    def test_query_is_bounded_escaped_and_like_metacharacters_are_literal(self):
        for query in ("%", "_", "<script>search_marker</script>"):
            html = self.search(query)
            self.assert_rows(html, 0)
            self.assertNotIn("<script>search_marker", html)
        html = self.search("z" * 130)
        inputs = [attrs for tag, attrs in Elements(html).tags if tag == "input"]
        field = next(attrs for attrs in inputs if attrs.get("name") == "member_q")
        self.assertEqual(field["value"], "z" * 100)

    def test_password_hashes_and_contact_fields_are_not_search_keys(self):
        for query in ("1234", "01000000000", self.student.password_hash):
            self.assert_rows(self.search(query), 0)
        html = self.search("student-one")
        for account in (self.student, self.teacher, self.master):
            self.assertNotIn(account.password_hash, html)

    def test_admin_can_search_church_by_manager_name_or_partial_id(self):
        self.master.full_name = "검토 교사"
        db.session.commit()
        self.sign_in(self.admin)
        for query in ("검토", "ster-test", "교회 1"):
            html = self.client.get("/school/", query_string={
                "tab": "organizations", "church_q": query,
            }).get_data(as_text=True)
            self.assertIn("검색 결과 1곳 / 전체 2곳", html)
        html = self.client.get("/school/?tab=organizations&church_q=%25").get_data(as_text=True)
        self.assertIn("검색 결과 0곳 / 전체 2곳", html)

    def test_global_id_lookup_entry_is_available_only_to_admin(self):
        self.assertNotIn('href="/admin/users"', self.search(""))
        self.sign_in(self.admin)
        self.assertIn('href="/admin/users"', self.search(""))
