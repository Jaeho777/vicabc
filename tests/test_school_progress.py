"""School progress regression tests against isolated synthetic data."""

import json
from datetime import datetime, timedelta

from flask import g
from support import school as fixtures

from app.extensions import db
from app.models import (
    StoryProgress,
    User,
    Vocabulary,
)
from app.models.school import (
    LearningRecord,
    LearningScope,
    LoginRecord,
    Membership,
)
from app.services.school_activity import assign_scope, summary


class SchoolProgressTests(fixtures.SchoolFixture):
    def test_course_boxes_show_name_grade_and_not_percentages(self):
        self.sign_in(self.student)
        db.session.add(
            LoginRecord(
                user_id=self.student.id, logged_in_at=datetime(2026, 11, 8, 3, 20)
            )
        )
        db.session.commit()
        html = self.client.get("/auth/profile").get_data(as_text=True)
        for text in (
            "학습 현황",
            "초등 1학년",
            "마지막 접속 2026년 11월 8일 12:20",
            'class="chip',
            "VOCA",
            "Village",
            "Story",
        ):
            self.assertIn(text, html)
        for text in (
            "<progress",
            "접속률",
            "학습 지도",
            "learning-stage",
            "learning-map.js",
            "계산하나요",
        ):
            self.assertNotIn(text, html)

    def test_student_details_saves_grade_and_two_contact_numbers(self):
        self.sign_in(self.teacher)
        response = self.post(
            f"/school/students/{self.student.id}/details",
            grade="중등:2",
            phone="010-0000-1234",
            parent_phone="010-1111-2222",
        )
        self.assertEqual(response.status_code, 303)
        db.session.refresh(self.student)
        self.assertEqual(
            (
                self.student.grade,
                self.student.education_level,
                self.student.phone,
                self.student.parent_phone,
            ),
            (2, "중등", "01000001234", "01011112222"),
        )
        self.assertTrue(self.student.check_password("1234"))
        html = self.client.get(response.location).get_data(as_text=True)
        self.assertIn("중등 2학년", html)
        self.assertIn("01011112222", html)

    def test_latest_position_per_domain_is_not_lost_after_fifty_other_attempts(self):
        now = datetime.utcnow()
        db.session.add(
            LearningRecord(
                user_id=self.student.id,
                domain="story",
                content_key=str(self.story.id),
                stage=self.chapter.title,
                item_number=1,
                score=80,
                completed=True,
                action="submitted",
                recorded_at=now - timedelta(days=2),
            )
        )
        for i in range(60):
            db.session.add(
                LearningRecord(
                    user_id=self.student.id,
                    domain="voca",
                    content_key=str(self.word.id),
                    stage=self.level.name,
                    item_number=99,
                    score=80,
                    completed=True,
                    action="submitted",
                    recorded_at=now - timedelta(minutes=i),
                )
            )
        db.session.commit()
        report = summary(self.student)["learning_map"]
        self.assertIsNotNone(report["areas"][2]["position"])
        self.assertEqual(report["areas"][0]["position"]["item_number"], 1)
        self.assertEqual(report["areas"][0]["attempted"], 1)

    def test_legacy_village_position_does_not_mark_earlier_lessons_visited(self):
        from app.models.village_progress import VillageProgress

        db.session.add(
            VillageProgress(
                user_id=self.student.id,
                village_number=1,
                lesson_number=5,
                study_count=1,
            )
        )
        db.session.commit()
        village = summary(self.student)["learning_map"]["areas"][1]
        self.assertEqual(village["attempted"], 1)
        self.assertEqual(village["position"]["item_number"], 5)
        self.assertIsNone(village["stages"][0]["done"])

    def test_grade_query_defaults_to_students_grade_and_never_changes_saved_scope(self):
        self.student.grade = 2
        scope = db.session.get(LearningScope, self.student.id)
        before = scope.catalog_json
        db.session.commit()
        self.sign_in(self.student)
        html = self.client.get("/auth/profile").get_data(as_text=True)
        self.assertIn('<option value="2" selected>2학년', html)
        self.assertEqual(summary(self.student)["learning_map"]["areas"][1]["total"], 48)
        self.assertEqual(self.client.get("/auth/profile?grade=4").status_code, 200)
        db.session.refresh(self.student)
        db.session.refresh(scope)
        self.assertEqual(self.student.grade, 2)
        self.assertEqual(scope.catalog_json, before)

    def test_invalid_grade_filters_are_rejected_and_cannot_bypass_student_access(self):
        self.sign_in(self.teacher)
        for grade in ("0", "7", "x", "1.5", "-1"):
            self.assertEqual(
                self.client.get(
                    f"/school/students/{self.student.id}?grade={grade}"
                ).status_code,
                400,
            )
        self.assertEqual(
            self.client.get(
                f"/school/students/{self.other_student.id}?grade=2"
            ).status_code,
            404,
        )
        self.sign_in(self.student)
        self.assertEqual(self.client.get("/auth/profile?grade=x").status_code, 400)

    def test_roster_grade_brief_agrees_with_student_detail(self):
        from app.services.school_activity import roster_learning_briefs

        self.student.grade = 2
        db.session.add(
            LearningRecord(
                user_id=self.student.id,
                domain="village",
                content_key="5:1",
                stage="Village 5",
                item_number=1,
                action="viewed",
            )
        )
        db.session.add(
            LearningRecord(
                user_id=self.student.id,
                domain="village",
                content_key="1:1",
                stage="Village 1",
                item_number=1,
                action="viewed",
            )
        )
        db.session.commit()
        detail = summary(self.student)["learning_map"]["areas"][1]
        brief = roster_learning_briefs([self.student])[self.student.id]["report"][
            "areas"
        ][1]
        self.assertEqual(
            (detail["attempted"], detail["total"], detail["percent"]), (1, 48, 2.1)
        )
        self.assertEqual(brief["percent"], detail["percent"])
        self.sign_in(self.teacher)
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertNotIn("상세내용", html)
        self.assertIn("2학년 기준", html)
        self.assertIn("Village · 2학년 1과", html)
        self.assertNotIn("학생 둘", html)

    def test_dashboard_titles_use_church_and_teacher_position(self):
        self.teacher.full_name = "김선생"
        db.session.commit()
        self.sign_in(self.teacher)
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertIn("교사 김선생 관리페이지", html)
        self.assertIn("교회 1 김선생 일반교사", html)
        self.sign_in(self.master)
        self.assertIn(
            "교회 1 총관리자 교사", self.client.get("/school/").get_data(as_text=True)
        )

    def test_legacy_bible_scope_grade_is_resolved_without_rewriting_snapshot(self):
        scope = db.session.get(LearningScope, self.student.id)
        entries = json.loads(scope.catalog_json)
        for entry in entries:
            if entry["domain"] == "story":
                for key in ("grade", "semester", "curriculum_number"):
                    entry.pop(key, None)
        scope.catalog_json = json.dumps(entries)
        before = scope.catalog_json
        db.session.commit()
        bible = summary(self.student)["learning_map"]["areas"][2]
        self.assertEqual(bible["total"], 1)
        self.assertEqual(scope.catalog_json, before)

    def test_completion_bar_does_not_count_a_low_score_submission(self):
        self.student.grade = 0
        db.session.commit()
        self.sign_in(self.student)
        self.assertEqual(self.save(score=40).status_code, 200)
        voca = summary(self.student)["learning_map"]["areas"][0]
        self.assertEqual(
            (voca["attempted"], voca["progress_count"], voca["percent"]), (1, 0, 0)
        )
        self.assertEqual(self.save(score=90).status_code, 200)
        voca = summary(self.student)["learning_map"]["areas"][0]
        self.assertEqual((voca["progress_count"], voca["percent"]), (1, 100))
        html = self.client.get("/auth/profile?grade=1").get_data(as_text=True)
        self.assertNotIn("<progress", html)
        self.assertIn('data-state="complete"', html)

    def test_roster_completion_matches_student_completion_not_attempts(self):
        from app.services.school_activity import roster_learning_briefs

        self.student.grade = 0
        db.session.commit()
        self.sign_in(self.student)
        for score, expected in ((40, 0), (90, 100)):
            self.assertEqual(self.save(score=score).status_code, 200)
            detail = summary(self.student)["learning_map"]["areas"][0]
            brief = roster_learning_briefs([self.student])[self.student.id]["report"][
                "areas"
            ][0]
            self.assertEqual(detail["percent"], expected)
            self.assertEqual(brief["percent"], expected)

    def test_sixth_grade_bible_is_available_without_fake_voca_assignment(self):
        self.chapter.grade = 6
        self.student.grade = 6
        scope = db.session.get(LearningScope, self.student.id)
        entries = json.loads(scope.catalog_json)
        for entry in entries:
            if entry["domain"] == "story":
                entry["grade"] = 6
        scope.catalog_json = json.dumps(entries)
        db.session.commit()
        self.sign_in(self.student)
        report = summary(self.student)["learning_map"]
        self.assertEqual(report["grade"], 6)
        self.assertIsNone(report["areas"][0]["percent"])
        self.assertEqual(report["areas"][2]["total"], 1)
        self.assertEqual(self.client.get("/auth/profile?grade=6").status_code, 200)

    def test_village_twelfth_lesson_is_visible_without_false_completion(self):
        self.sign_in(self.student)
        response = self.client.post(
            "/village/save_progress",
            json={"village_number": 1, "lesson_number": 12},
            headers={"X-CSRF-Token": "school-test-csrf"},
        )
        self.assertEqual(response.status_code, 200)
        village = summary(self.student)["learning_map"]["areas"][1]
        self.assertEqual((village["progress_count"], village["total"]), (1, 48))
        self.assertEqual(village["metric_label"], "열람률")
        self.assertEqual(village["position"]["item_number"], 12)

    def test_word_and_story_save_append_history_with_authenticated_identity(self):
        self.sign_in(self.student)
        self.assertEqual(self.save(user_id=self.other_student.id).status_code, 200)
        self.assertEqual(self.save("story").status_code, 200)
        self.assertEqual(
            LearningRecord.query.filter_by(user_id=self.student.id).count(), 2
        )
        self.assertEqual(
            LearningRecord.query.filter_by(user_id=self.other_student.id).count(), 0
        )

    def test_repeat_attempts_keep_history_but_not_duplicate_progress_or_completion(
        self,
    ):
        self.sign_in(self.student)
        self.save(score=90)
        self.save(score=20)
        self.assertEqual(LearningRecord.query.count(), 2)
        report = summary(self.student)
        word_area = next(a for a in report["areas"] if a["domain"] == "voca")
        self.assertEqual(word_area["attempted"], 1)
        self.assertEqual(word_area["done"], 1)

    def test_fixed_scope_does_not_change_when_content_is_added(self):
        before = json.loads(db.session.get(LearningScope, self.student.id).catalog_json)
        db.session.add(Vocabulary(level_id=self.level.id, word="new", meaning="새"))
        db.session.commit()
        assign_scope(self.student)
        db.session.commit()
        after = json.loads(db.session.get(LearningScope, self.student.id).catalog_json)
        self.assertEqual(before, after)

    def test_legacy_story_visit_without_result_does_not_count_as_submission(self):
        db.session.add(
            StoryProgress(
                user_id=self.student.id,
                story_id=self.story.id,
                status=1,
                study_count=0,
                total_score=0,
            )
        )
        db.session.commit()
        area = next(a for a in summary(self.student)["areas"] if a["domain"] == "story")
        self.assertEqual(area["attempted"], 0)

    def test_history_pagination_and_xss_escaping(self):
        self.student.full_name = "<script>alert(1)</script>"
        db.session.add_all(
            [
                LearningRecord(
                    user_id=self.student.id,
                    domain="voca",
                    content_key=str(i),
                    stage="<img src=x onerror=alert(1)>",
                    item_number=i,
                    action="submitted",
                )
                for i in range(53)
            ]
        )
        db.session.commit()
        html = self.client.get(
            f"/school/students/{self.student.id}/history?page=2"
        ).get_data(as_text=True)
        self.assertIn("<span>2 / 2</span>", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)

    def test_randomized_word_position_matches_saved_session_order(self):
        self.sign_in(self.student)
        with self.client.session_transaction() as session:
            session[f"level_{self.level.id}_words"] = [99999, self.word.id]
        self.save()
        self.assertEqual(LearningRecord.query.one().item_number, 2)

    def test_new_student_signup_assigns_scope_and_ignores_staff_role_fields(self):
        with self.client.session_transaction() as session:
            session.clear()
            session["auth_csrf"] = "signup-token"
        g.pop("_login_user", None)
        data = {
            "csrf_token": "signup-token",
            "username": "public-student",
            "password": "1234",
            "confirm_password": "1234",
            "full_name": "가입 학생",
            "gender": "미입력",
            "age": "10",
            "grade": "1",
            "church": "미배정 교회",
            "parent_phone": "01000000000",
            "security_question": "질문",
            "security_answer": "답",
            "agree": "1",
            "is_admin": "1",
            "role": "master",
        }
        response = self.client.post("/auth/register", data=data)
        self.assertEqual(response.status_code, 302)
        account = User.query.filter_by(username="public-student").one()
        self.assertFalse(account.is_admin)
        self.assertIsNone(Membership.query.filter_by(user_id=account.id).first())
        self.assertIsNotNone(db.session.get(LearningScope, account.id))
