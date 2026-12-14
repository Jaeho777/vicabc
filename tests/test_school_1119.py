"""11/19 requirements: real routes, isolated database, no production access."""

from datetime import date, datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import tempfile
from unittest import TestCase
from unittest.mock import patch

from app.extensions import db
from app.models.certification import Certification
from app.models.school import Membership, StudentAcademicYear, LearningScope
from app.models.story_certification import StoryCertification
from app.models.village_certification import VillageCertification
from app.services.account_search import search_accounts
from app.services.school_activity import summary, roster_learning_briefs
from app.services.student_grades import (
    academic_year,
    reset_grade_year,
    synchronize_grades,
    next_grade,
)
import test_school as fixtures
from test_school import user


class SchoolNovember19Tests(TestCase):
    setUp = fixtures.SchoolTests.setUp
    tearDown = fixtures.SchoolTests.tearDown
    sign_in = fixtures.SchoolTests.sign_in
    post = fixtures.SchoolTests.post
    save = fixtures.SchoolTests.save

    def test_search_is_bounded_and_does_not_expose_contacts_or_hashes(self):
        registered = user("ready-student")
        registered.phone, registered.parent_phone = "01099998888", "01088887777"
        for number in range(12):
            user(f"ready-{number:02d}")
        db.session.commit()
        self.sign_in(self.admin)
        html = self.client.get(
            "/school/?tab=organizations&setup=1&owner_q=ready-student"
        ).get_data(as_text=True)
        self.assertIn(registered.username, html)
        self.assertNotIn(registered.phone, html)
        self.assertNotIn(registered.parent_phone, html)
        self.assertNotIn(registered.password_hash, html)
        self.assertLessEqual(
            len(search_accounts(self.master, self.org, "student", "ready")), 10
        )
        self.assertEqual(search_accounts(self.master, self.org, "student", "re"), [])
        self.assertEqual(search_accounts(self.master, self.org, "student", "%%%"), [])

    def test_search_excludes_admin_and_already_assigned_accounts(self):
        self.assertEqual(
            search_accounts(self.master, self.org, "student", "student-one"), []
        )
        self.assertEqual(
            search_accounts(self.master, self.org, "student", "admin-test"), []
        )
        self.sign_in(self.teacher)
        self.assertEqual(
            self.client.get("/school/?tab=teachers&form=search&q=teacher").status_code,
            403,
        )
        self.sign_in(self.student)
        self.assertEqual(
            self.client.get("/school/?form=search&q=ready").status_code, 403
        )

    def test_direct_link_cannot_bypass_search_to_demote_legacy_admin(self):
        administrator = user("legacy-admin", admin=True)
        administrator.admin_type = "B"
        db.session.commit()
        response = self.post(
            "/school/accounts",
            username=administrator.username,
            existing="1",
            role="student",
        )
        self.assertEqual(response.status_code, 400)
        db.session.refresh(administrator)
        self.assertTrue(administrator.is_admin)
        self.assertEqual(administrator.admin_type, "B")
        self.assertIsNone(Membership.query.filter_by(user_id=administrator.id).first())

    def test_search_name_is_html_escaped(self):
        registered = user("unsafe-name")
        registered.full_name = '<img src=x onerror="alert(1)">'
        db.session.commit()
        self.sign_in(self.admin)
        html = self.client.get("/school/?tab=organizations&setup=1&owner_q=unsafe").get_data(as_text=True)
        self.assertIn("&lt;img", html)
        self.assertNotIn(registered.full_name, html)

    def test_owner_search_selects_only_registered_unassigned_users(self):
        registered = user("ready-owner")
        db.session.commit()
        self.sign_in(self.admin)
        html = self.client.get(
            "/school/?tab=organizations&setup=1&owner_q=ready"
        ).get_data(as_text=True)
        self.assertIn(f'value="{registered.username}"', html)
        self.assertIn('name="owner_q"', html)
        self.assertNotIn('name="password"', html)
        self.assertNotIn("school-role-guide", html)

    def test_link_keeps_existing_identity_and_opens_contact_editor(self):
        registered = user("ready-link")
        original_hash = registered.password_hash
        db.session.commit()
        self.sign_in(self.teacher)
        before = Membership.query.count()
        response = self.post(
            "/school/accounts",
            username=registered.username,
            existing="1",
            role="student",
        )
        self.assertEqual(response.status_code, 303)
        self.assertIn("edit=1", response.location)
        self.assertEqual(Membership.query.count(), before + 1)
        self.assertEqual(registered.password_hash, original_hash)
        html = self.client.get(response.location).get_data(as_text=True)
        self.assertRegex(html, r'id="student-details"[^>]*open')
        self.assertIn('name="parent_phone"', html)
        # Linking the same user twice must not consume another seat.
        self.assertEqual(
            self.post(
                "/school/accounts",
                username=registered.username,
                existing="1",
                role="student",
            ).status_code,
            400,
        )
        self.assertEqual(Membership.query.count(), before + 1)

    def test_contact_update_requires_csrf_and_assigned_student(self):
        self.sign_in(self.teacher)
        endpoint = f"/school/students/{self.student.id}/details"
        self.assertEqual(
            self.client.post(endpoint, data={"phone": "01012345678"}).status_code, 400
        )
        self.assertEqual(
            self.post(
                f"/school/students/{self.other_student.id}/details",
                grade="초등:2",
                phone="01012345678",
                parent_phone="01087654321",
            ).status_code,
            404,
        )
        self.sign_in(self.student)
        self.assertEqual(
            self.post(
                endpoint,
                grade="초등:2",
                phone="01012345678",
                parent_phone="01087654321",
            ).status_code,
            403,
        )

    def test_invalid_parent_contact_does_not_partially_change_grade_or_phone(self):
        self.sign_in(self.teacher)
        original = (self.student.grade, self.student.phone, self.student.parent_phone)
        for parent in (None, "", "<script>", "123", "010\n12345678"):
            fields = dict(grade="초등:3", phone="010-1234-5678")
            if parent is not None:
                fields["parent_phone"] = parent
            response = self.post(
                f"/school/students/{self.student.id}/details", **fields
            )
            self.assertEqual(response.status_code, 400)
            db.session.refresh(self.student)
            self.assertEqual(
                (self.student.grade, self.student.phone, self.student.parent_phone),
                original,
            )

    def test_student_table_merges_details_and_displays_teacher_real_name(self):
        self.sign_in(self.teacher)
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertNotIn("상세내용", html)
        self.assertNotIn("내 담당", html)
        self.assertIn(self.teacher.full_name, html)
        self.assertIn("학습현황 보기", html)
        self.assertEqual(html.count('<th scope="col">학습현황</th>'), 1)

    def test_home_starts_with_learning_and_links_voca_village_bible_in_order(self):
        self.sign_in(self.student)
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("학생 하나의 학습현황", html)
        self.assertLess(
            html.index('class="learning-overview"'),
            html.index('class="reference-products"'),
        )
        products = html[
            html.index('class="reference-products"') : html.index(
                'class="reference-lower-grid"'
            )
        ]
        self.assertLess(
            products.index("reference-product-voca"),
            products.index("reference-product-village"),
        )
        self.assertLess(
            products.index("reference-product-village"),
            products.index("reference-product-story"),
        )
        self.assertNotIn("<progress", html)
        self.assertTrue(response.cache_control.no_store)

    def test_only_passed_exact_course_records_become_certified_boxes(self):
        db.session.add_all(
            [
                Certification(
                    user_id=self.student.id,
                    level_id=self.level.id,
                    passed=True,
                    score=90,
                ),
                StoryCertification(
                    user_id=self.student.id,
                    chapter_id=self.chapter.id,
                    passed=False,
                    score=30,
                ),
                VillageCertification(
                    user_id=self.student.id, level_label="A2", passed=True, score=88
                ),
            ]
        )
        db.session.commit()
        report = summary(self.student)["learning_map"]
        self.assertEqual(report["areas"][0]["certification_label"], "1학년 1과")
        self.assertEqual(report["areas"][0]["stages"][0]["state"], "certified")
        self.assertEqual(report["areas"][2]["certification_label"], "기록 없음")
        self.assertIn("과별 정보 없음", report["areas"][1]["certification_label"])
        self.assertTrue(
            all(s["state"] != "certified" for s in report["areas"][1]["stages"])
        )
        roster = roster_learning_briefs([self.student])[self.student.id]["report"]
        self.assertEqual(roster["areas"][0]["certification_label"], "1학년 1과")

    def test_missing_grade_requires_read_only_selection_not_all_grade_boxes(self):
        self.student.grade, self.student.education_level = 0, None
        db.session.commit()
        self.sign_in(self.student)
        for path in ("/", "/auth/profile"):
            response = self.client.get(path)
            html = response.get_data(as_text=True)
            self.assertEqual(response.status_code, 200)
            self.assertIn('id="learning-grade"', html)
            self.assertNotIn('class="learning-course-box"', html)
            selected = self.client.get(path + "?grade=2").get_data(as_text=True)
            self.assertIn("2학년 · 4개 과정", selected)
            self.assertIn('class="learning-course-box"', selected)
        db.session.refresh(self.student)
        self.assertEqual(self.student.grade, 0)

    def test_legacy_scope_gets_course_certification_without_rewriting_saved_json(self):
        import json

        scope = db.session.get(LearningScope, self.student.id)
        entries = json.loads(scope.catalog_json)
        for entry in entries:
            entry.pop("stage_key", None)
        scope.catalog_json = json.dumps(entries)
        saved = scope.catalog_json
        db.session.add(
            Certification(user_id=self.student.id, level_id=self.level.id, passed=True)
        )
        db.session.commit()
        report = summary(self.student)["learning_map"]
        self.assertEqual(report["areas"][0]["stages"][0]["state"], "certified")
        self.assertEqual(report["areas"][1]["stages"][0]["link_id"], 1)
        self.assertEqual(scope.catalog_json, saved)

    def test_march_first_not_calendar_january_is_the_promotion_boundary(self):
        self.assertEqual(academic_year(date(2027, 1, 1)), 2026)
        self.assertEqual(academic_year(date(2027, 2, 28)), 2026)
        self.assertEqual(academic_year(date(2027, 3, 1)), 2027)
        self.assertEqual(academic_year(date(2028, 2, 29)), 2027)

    def test_roster_and_detail_both_use_latest_in_grade_learning_position(self):
        from app.models.school import LearningRecord

        now = datetime.now()
        self.student.grade = 2
        for key, at in (
            ("5:1", now - timedelta(days=1)),
            ("8:1", now),
            ("1:1", now + timedelta(hours=1)),
        ):
            db.session.add(
                LearningRecord(
                    user_id=self.student.id,
                    domain="village",
                    content_key=key,
                    stage="Village " + key.split(":")[0],
                    item_number=1,
                    action="viewed",
                    recorded_at=at,
                )
            )
        db.session.commit()
        detail = summary(self.student)["learning_map"]["areas"][1]
        roster = roster_learning_briefs([self.student])[self.student.id]["report"][
            "areas"
        ][1]
        self.assertEqual(detail["learning_label"], "2학년 4과")
        self.assertEqual(roster["learning_label"], detail["learning_label"])

    def test_promotion_is_once_per_school_year_and_preserves_learning_scope(self):
        scope = db.session.get(LearningScope, self.student.id).catalog_json
        original_hash = self.student.password_hash
        reset_grade_year(self.student, date(2026, 11, 23))
        db.session.commit()
        self.assertEqual(synchronize_grades([self.student], date(2027, 2, 28)), 0)
        self.assertEqual(synchronize_grades([self.student], date(2027, 3, 1)), 1)
        db.session.commit()
        self.assertEqual(
            (self.student.education_level, self.student.grade), ("초등", 2)
        )
        self.assertEqual(synchronize_grades([self.student], date(2027, 3, 1)), 0)
        self.assertEqual(self.student.password_hash, original_hash)
        self.assertEqual(
            db.session.get(LearningScope, self.student.id).catalog_json, scope
        )

    def test_initial_legacy_baseline_never_guesses_elapsed_years(self):
        self.student.registered_date = self.student.registered_date.replace(year=2020)
        self.assertEqual(synchronize_grades([self.student], date(2026, 11, 23)), 1)
        db.session.commit()
        self.assertEqual(self.student.grade, 1)
        self.assertEqual(
            db.session.get(StudentAcademicYear, self.student.id).academic_year, 2026
        )

    def test_school_transition_and_graduation_cap(self):
        self.student.education_level, self.student.grade = "초등", 6
        self.assertEqual(next_grade(self.student, 1), ("중등", 1))
        self.assertEqual(next_grade(self.student, 4), ("고등", 1))
        self.assertEqual(next_grade(self.student, 7), ("졸업", 0))
        self.assertEqual(next_grade(self.student, 20), ("졸업", 0))
        self.student.education_level, self.student.grade = "기타", 0
        self.assertIsNone(next_grade(self.student, 1))

    def test_manual_grade_edit_resets_baseline_without_double_promotion(self):
        reset_grade_year(self.student, date(2026, 11, 23))
        db.session.commit()
        self.sign_in(self.teacher)
        with patch("app.services.student_grades.academic_year", return_value=2027):
            response = self.post(
                f"/school/students/{self.student.id}/details",
                grade="초등:3",
                phone="01011112222",
                parent_phone="01022223333",
            )
            self.assertEqual(response.status_code, 303)
            self.assertEqual(synchronize_grades([self.student]), 0)
            self.assertEqual(self.student.grade, 3)

    def test_promotion_command_supports_dry_run_and_idempotent_catchup(self):
        reset_grade_year(self.student, date(2026, 11, 23))
        db.session.commit()
        with patch("app.services.student_grades.academic_year", return_value=2027):
            result = self.app.test_cli_runner().invoke(
                args=["promote-students", "--dry-run"]
            )
            self.assertEqual(result.exit_code, 0, result.output)
            db.session.expire_all()
            self.assertEqual(self.student.grade, 1)
            result = self.app.test_cli_runner().invoke(args=["promote-students"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(self.student.grade, 2)
            result = self.app.test_cli_runner().invoke(args=["promote-students"])
            self.assertEqual(result.exit_code, 0, result.output)
            self.assertEqual(self.student.grade, 2)

    def test_first_baseline_dry_run_saves_nothing(self):
        self.assertEqual(StudentAcademicYear.query.count(), 0)
        result = self.app.test_cli_runner().invoke(
            args=["promote-students", "--dry-run"]
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertEqual(StudentAcademicYear.query.count(), 0)

    def test_maintenance_app_skips_startup_content_writes(self):
        from app import create_app

        with patch("app.inspect") as inspect_db:
            maintenance_app = create_app(
                {
                    "SECRET_KEY": "maintenance-test-secret-that-is-long-enough",
                    "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
                    "MAINTENANCE_ONLY": True,
                }
            )
        self.assertIn("promote-students", maintenance_app.cli.commands)
        inspect_db.assert_not_called()

    def test_mysql_two_requests_do_not_promote_twice(self):
        if db.engine.dialect.name != "mysql":
            self.skipTest("Requires the guarded isolated MySQL test database")
        reset_grade_year(self.student, date(2026, 11, 23))
        db.session.commit()
        user_id = self.student.id
        db.session.remove()
        barrier = Barrier(2)

        def promote(_):
            with self.app.app_context():
                account = db.session.get(fixtures.User, user_id)
                barrier.wait(timeout=10)
                try:
                    changed = synchronize_grades([account], date(2027, 3, 1))
                    db.session.commit()
                    return changed
                finally:
                    db.session.remove()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(promote, [1, 2])), [0, 1])
        self.assertEqual(db.session.get(fixtures.User, user_id).grade, 2)


class PromotionConcurrencyTests(TestCase):
    def test_two_requests_cannot_promote_the_same_student_twice(self):
        with tempfile.TemporaryDirectory(prefix="vic-grade-concurrency-") as folder:
            app = fixtures.isolated_app("sqlite:///" + folder + "/test.sqlite3")
            with app.app_context():
                db.create_all()
                account = user("concurrent-promotion")
                reset_grade_year(account, date(2026, 11, 23))
                db.session.commit()
                account_id = account.id
            barrier = Barrier(2)

            def promote(_):
                with app.app_context():
                    account = db.session.get(fixtures.User, account_id)
                    barrier.wait(timeout=5)
                    try:
                        changed = synchronize_grades([account], date(2027, 3, 1))
                        db.session.commit()
                        return changed
                    finally:
                        db.session.remove()

            with ThreadPoolExecutor(max_workers=2) as pool:
                self.assertEqual(sorted(pool.map(promote, [1, 2])), [0, 1])
            with app.app_context():
                self.assertEqual(db.session.get(fixtures.User, account_id).grade, 2)
                self.assertEqual(
                    db.session.get(StudentAcademicYear, account_id).academic_year, 2027
                )
                db.session.remove()
                db.engine.dispose()
