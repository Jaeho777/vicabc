"""Church lookup and read-only, independent Village grade selection."""

import json
from datetime import datetime, timedelta
from unittest import TestCase

from support import school as fixtures
from support.curriculum import curriculum

from app.extensions import db
from app.models.school import LearningRecord, LearningScope
from app.models.village_progress import VillageProgress
from app.services.grade_curriculum import grade_learning_map
from app.services.school_activity import summary


def area_html(html, domain):
    return html.split(f'data-domain="{domain}"', 1)[1].split("</article>", 1)[0]


class IndependentVillageGradeTests(TestCase):
    def report(self, village_grade=3, entries=None):
        return grade_learning_map(
            curriculum() if entries is None else entries,
            {("village", "9:1")},
            set(),
            {},
            2,
            village_grade=village_grade,
        )

    def test_only_village_uses_override_and_four_local_boxes(self):
        report = self.report()
        voca, village, bible = report["areas"]
        self.assertEqual(report["grade"], 2)
        self.assertEqual([a["grade"] for a in report["areas"]], [2, 3, 2])
        self.assertEqual([s["number"] for s in voca["stages"]], [5, 6, 7, 8])
        self.assertEqual([s["number"] for s in village["stages"]], [9, 10, 11, 12])
        self.assertEqual([s["lesson"] for s in village["stages"]], [1, 2, 3, 4])
        self.assertEqual(village["stages"][0]["state_label"], "학습중")
        self.assertEqual(village["learning_label"], "3학년 1과")
        self.assertEqual(bible["scope_label"], "2학년")

    def test_missing_selected_courses_are_not_replaced_with_own_grade(self):
        village = self.report(entries=[])["areas"][1]
        self.assertEqual(village["expected_stages"], 4)
        self.assertEqual([s["number"] for s in village["stages"]], [9, 10, 11, 12])
        self.assertTrue(all(s["state"] == "unavailable" for s in village["stages"]))

    def test_saved_scope_is_immutable_and_default_is_unchanged(self):
        entries = curriculum()
        before = json.dumps(entries, sort_keys=True)
        self.report(entries=entries)
        self.assertEqual(json.dumps(entries, sort_keys=True), before)
        self.assertEqual(self.report(None)["areas"][1]["grade"], 2)

    def test_invalid_village_grades_are_rejected(self):
        for grade in (0, 5, 6, True, "3"):
            with self.subTest(grade=grade), self.assertRaises(ValueError):
                self.report(grade)

    def test_course_certification_is_limited_to_selected_grade(self):
        report = grade_learning_map(
            curriculum(),
            set(),
            set(),
            {},
            2,
            certifications={("village", "village:5"), ("village", "village:10")},
            village_grade=3,
        )
        village = report["areas"][1]
        self.assertEqual(village["certification_label"], "3학년 2과")
        self.assertEqual(
            [s["state"] for s in village["stages"]],
            ["not-started", "certified", "not-started", "not-started"],
        )


class ChurchSearchAndGradeTests(fixtures.SchoolFixture):
    def test_admin_search_filters_church_names_not_members_or_switcher(self):
        self.sign_in(self.admin)
        response = self.client.get("/school/?tab=organizations&church_q=회+1")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('name="church_q"', html)
        self.assertIn("검색 결과 1곳 / 전체 2곳", html)
        cards = html.split('<div class="school-organization-grid">')[1]
        self.assertIn("<h3>교회 1</h3>", cards)
        self.assertNotIn("<h3>교회 2</h3>", cards)
        self.assertIn("교회 추가", html)

    def test_search_whitespace_and_clear_show_all_churches(self):
        self.sign_in(self.admin)
        for query in ("", "   "):
            html = self.client.get(
                "/school/", query_string={"church_q": query}
            ).get_data(as_text=True)
            self.assertIn("<h3>교회 1</h3>", html)
            self.assertIn("<h3>교회 2</h3>", html)

    def test_admin_can_find_church_by_assigned_owner_id(self):
        self.sign_in(self.admin)
        self.master.username = "owner-search@example.com"
        db.session.commit()
        for query in ("owner-search@example.com", "OWNER-SEARCH"):
            html = self.client.get(
                "/school/", query_string={"church_q": query}
            ).get_data(as_text=True)
            cards = html.split('<div class="school-organization-grid">')[1]
            self.assertIn("<h3>교회 1</h3>", cards)
            self.assertNotIn("<h3>교회 2</h3>", cards)
            self.assertIn("owner-search@example.com", cards)

    def test_search_does_not_match_a_students_id_as_church_owner(self):
        self.sign_in(self.admin)
        html = self.client.get(
            "/school/", query_string={"church_q": self.student.username}
        ).get_data(as_text=True)
        self.assertIn("검색 결과가 없습니다", html)

    def test_sql_wildcards_are_literal_not_match_all(self):
        self.sign_in(self.admin)
        for query in ("%", "_", "' OR 1=1 --"):
            html = self.client.get(
                "/school/", query_string={"church_q": query}
            ).get_data(as_text=True)
            self.assertIn("검색 결과가 없습니다", html)
            self.assertNotIn("<h3>교회 1</h3>", html)

    def test_query_is_bounded_and_html_escaped(self):
        self.sign_in(self.admin)
        query = '<script>alert("church")</script>' + "가" * 200
        html = self.client.get("/school/", query_string={"church_q": query}).get_data(
            as_text=True
        )
        self.assertNotIn("<script>alert", html)
        self.assertIn("&lt;script&gt;", html)
        self.assertNotIn("가" * 100, html)

    def test_non_admin_cannot_search_churches(self):
        for account in (self.master, self.teacher, self.student):
            self.sign_in(account)
            self.assertEqual(
                self.client.get("/school/?tab=organizations&church_q=교회").status_code,
                403,
            )

    def test_search_does_not_disable_existing_owner_search(self):
        self.sign_in(self.admin)
        html = self.client.get(
            "/school/?tab=organizations&setup=1&church_q=교회&owner_q=unknown"
        ).get_data(as_text=True)
        self.assertIn('id="church-query"', html)
        self.assertIn('id="church-owner-query"', html)
        self.assertIn('name="master_username"', html)

    def test_profile_and_home_show_selected_village_only(self):
        self.student.grade = 2
        db.session.commit()
        self.sign_in(self.student)
        for path in ("/", "/auth/profile"):
            base = self.client.get(path).get_data(as_text=True)
            response = self.client.get(path, query_string={"village_grade": "3"})
            self.assertEqual(response.status_code, 200)
            html = response.get_data(as_text=True)
            village = area_html(html, "village")
            self.assertIn("3학년 · 4개 과정", village)
            self.assertIn("/village/9", village)
            self.assertNotIn("/village/5", village)
            self.assertEqual(village.count('class="learning-course-box"'), 4)
            self.assertIn('aria-current="true">3학년', village)
            for domain in ("voca", "story"):
                self.assertEqual(area_html(html, domain), area_html(base, domain))

    def test_registered_grade_scope_and_history_are_not_changed(self):
        self.student.grade = 2
        db.session.commit()
        self.sign_in(self.student)
        scope = db.session.get(LearningScope, self.student.id)
        before = (
            self.student.grade,
            scope.catalog_json,
            scope.version,
            LearningRecord.query.count(),
        )
        for grade in (1, 2, 3, 4):
            self.assertEqual(
                self.client.get(f"/auth/profile?village_grade={grade}").status_code, 200
            )
        db.session.expire_all()
        self.assertEqual(
            (
                self.student.grade,
                scope.catalog_json,
                scope.version,
                LearningRecord.query.count(),
            ),
            before,
        )

    def test_latest_position_filters_both_history_and_legacy_by_selected_grade(self):
        self.student.grade = 2
        now = datetime.utcnow()
        for key, minutes in (("9:1", 2), ("5:1", 0)):
            db.session.add(
                LearningRecord(
                    user_id=self.student.id,
                    domain="village",
                    content_key=key,
                    stage=f"Village {key.split(':')[0]}",
                    item_number=1,
                    action="viewed",
                    completed=False,
                    recorded_at=now - timedelta(minutes=minutes),
                )
            )
        db.session.add(
            VillageProgress(
                user_id=self.student.id,
                village_number=10,
                lesson_number=2,
                study_count=1,
                last_studied_at=now - timedelta(minutes=1),
            )
        )
        db.session.commit()
        selected = summary(self.student, village_grade=3)["learning_map"]["areas"][1]
        self.assertEqual(selected["learning_label"], "3학년 2과")
        self.assertEqual(
            [s["number"] for s in selected["stages"] if s["current"]], [10]
        )
        self.assertEqual(
            summary(self.student)["learning_map"]["areas"][1]["learning_label"],
            "2학년 1과",
        )

    def test_selector_links_retain_safe_filters_and_current_student_path(self):
        self.sign_in(self.teacher)
        response = self.client.get(
            f"/school/students/{self.student.id}?grade=2&days=7&village_grade=3&password=secret&next=https://example.com"
        )
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        village = area_html(html, "village")
        self.assertIn(
            f"/school/students/{self.student.id}?village_grade=4&amp;grade=2&amp;days=7#village-learning",
            village,
        )
        self.assertNotIn("secret", village)
        self.assertNotIn("example.com", village)

    def test_selecting_grade_does_not_bypass_student_authorization(self):
        self.sign_in(self.teacher)
        self.assertEqual(
            self.client.get(
                f"/school/students/{self.other_student.id}?village_grade=3"
            ).status_code,
            404,
        )
        self.sign_in(self.student)
        self.assertEqual(
            self.client.get(
                f"/school/students/{self.other_student.id}?village_grade=3"
            ).status_code,
            404,
        )

    def test_other_students_records_are_not_shown_for_selected_grade(self):
        db.session.add(
            LearningRecord(
                user_id=self.other_student.id,
                domain="village",
                content_key="9:1",
                stage="Village 9",
                item_number=1,
                action="viewed",
                completed=False,
            )
        )
        db.session.commit()
        village = summary(self.student, village_grade=3)["learning_map"]["areas"][1]
        self.assertTrue(all(s["state"] == "not-started" for s in village["stages"]))
        self.assertEqual(village["learning_label"], "학습 전")

    def test_invalid_query_grades_are_rejected_on_all_learning_pages(self):
        self.sign_in(self.student)
        for grade in ("", "0", "5", "6", "3.0", "true", "<script>"):
            for path in ("/", "/auth/profile", f"/school/students/{self.student.id}"):
                with self.subTest(grade=grade, path=path):
                    self.assertEqual(
                        self.client.get(
                            path, query_string={"village_grade": grade}
                        ).status_code,
                        400,
                    )
