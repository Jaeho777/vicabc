"""Accessible student detail action beside, not below, the learning summary."""

from unittest import TestCase

import test_school as fixtures
from test_school_1124 import Elements


class StudentStatusButtonTests(TestCase):
    setUp = fixtures.SchoolTests.setUp
    tearDown = fixtures.SchoolTests.tearDown
    sign_in = fixtures.SchoolTests.sign_in

    def buttons(self, html):
        return [attrs for tag, attrs in Elements(html).tags
                if tag == "a" and attrs.get("class") == "school-status-button"]

    def test_each_student_has_a_named_icon_link_to_their_existing_detail_page(self):
        html = self.client.get("/school/?tab=students").get_data(as_text=True)
        buttons = self.buttons(html)
        self.assertEqual(len(buttons), 2)
        for account, button in zip((self.student, self.other_student), buttons):
            self.assertEqual(button["href"], f"/school/students/{account.id}")
            self.assertEqual(button["aria-label"], account.full_name + " 학습현황 보기")
            self.assertEqual(button["title"], button["aria-label"])
            self.assertNotIn("onclick", button)

    def test_old_bottom_text_link_is_removed_and_summary_is_preserved(self):
        html = self.client.get("/school/?tab=students").get_data(as_text=True)
        self.assertNotIn('class="school-student-link"', html)
        self.assertNotIn(">학습현황 보기 <", html)
        self.assertEqual(html.count('class="school-learning-action"'), 2)
        self.assertEqual(html.count('class="school-learning-summary"'), 2)
        self.assertIn("최근 접속", html)

    def test_teacher_only_gets_icons_for_assigned_students_and_detail_authorization_stays(self):
        self.sign_in(self.teacher)
        html = self.client.get("/school/?tab=students").get_data(as_text=True)
        self.assertEqual(len(self.buttons(html)), 1)
        self.assertEqual(self.client.get(f"/school/students/{self.student.id}").status_code, 200)
        self.assertEqual(self.client.get(f"/school/students/{self.other_student.id}").status_code, 404)

    def test_teacher_roster_has_no_student_status_icon(self):
        html = self.client.get("/school/?tab=teachers").get_data(as_text=True)
        self.assertEqual(self.buttons(html), [])
