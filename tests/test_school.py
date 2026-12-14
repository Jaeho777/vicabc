"""10/30 school requests: isolated accounts, authorization and real routes."""

import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from flask import Flask, g

from app.extensions import db, login_manager
from app.models import (
    User,
    Level,
    Vocabulary,
    Chapter,
    Story,
    UserProgress,
    StoryProgress,
)
from app.models.school import (
    Organization,
    Membership,
    TeacherApplication,
    LoginRecord,
    LearningRecord,
    LearningScope,
    SchoolAudit,
    LearningCompletion,
    SCHOOL_MODELS,
)
from app.routes import main_bp
from app.routes.auth import auth_bp
from app.routes.admin import admin_bp
from app.routes.voca import voca_bp
from app.routes.story import story_bp
from app.routes.village import village_bp
from app.routes.exam import exam_bp
from app.school_setup import register_school
from app.services.school_accounts import (
    add_account,
    assign_student,
    create_organization,
    set_teacher_limit,
)
from app.services.school_activity import assign_scope, catalog, summary


def isolated_app(uri=None):
    if uri is None:
        uri = os.environ.get("VICABC_TEST_DATABASE_URI", "sqlite:///:memory:")
        if "VICABC_TEST_DATABASE_URI" in os.environ:
            from sqlalchemy.engine import make_url

            if not (make_url(uri).database or "").startswith("vicabc_test_"):
                raise RuntimeError("Integration tests require a vicabc_test_ database.")
    app = Flask("app")
    app.config.update(
        TESTING=True,
        SECRET_KEY="isolated-school-test-secret",
        SQLALCHEMY_DATABASE_URI=uri,
        SQLALCHEMY_TRACK_MODIFICATIONS=False,
    )
    db.init_app(app)
    login_manager.init_app(app)
    for blueprint in (
        auth_bp,
        main_bp,
        admin_bp,
        voca_bp,
        story_bp,
        village_bp,
        exam_bp,
    ):
        app.register_blueprint(blueprint)
    register_school(app)
    return app


def user(username, admin=False):
    account = User(
        username=username,
        full_name=username,
        gender="미입력",
        age=10,
        church="같은 이름의 교회",
        grade=1,
        parent_phone="",
        security_question="테스트",
        security_answer="테스트",
        is_admin=admin,
        admin_type="A" if admin else None,
    )
    account.set_password("test-password-1030")
    db.session.add(account)
    db.session.flush()
    return account


class SchoolTests(unittest.TestCase):
    def setUp(self):
        self.app = isolated_app()
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.admin = user("admin-test", True)
        self.master = user("master-test")
        self.other_master = user("other-master")
        self.org = create_organization(
            self.admin, "교회 1", "group", "class1", self.master
        )
        self.other_org = create_organization(
            self.admin, "교회 2", "group", "class2", self.other_master
        )
        self.teacher = add_account(
            self.master,
            self.org.id,
            "teacher-one",
            "교사 하나",
            "teacher-one-password",
            "teacher",
        )
        self.other_teacher = add_account(
            self.master,
            self.org.id,
            "teacher-two",
            "교사 둘",
            "teacher-two-password",
            "teacher",
        )
        self.student = add_account(
            self.teacher,
            self.org.id,
            "student-one",
            "학생 하나",
            "1234",
            "student",
            grade="초등:1",
            phone="01000000000",
        )
        self.other_student = add_account(
            self.other_teacher,
            self.org.id,
            "student-two",
            "학생 둘",
            "5678",
            "student",
            grade="초등:2",
            phone="01000000000",
        )
        self.level = Level(name="Village 1 학교", category="VOCA")
        self.chapter = Chapter(
            grade=1, semester=1, order=1, title="스토리 1", category="초등"
        )
        db.session.add_all([self.level, self.chapter])
        db.session.flush()
        self.word = Vocabulary(level_id=self.level.id, word="book", meaning="책")
        self.story = Story(
            chapter_id=self.chapter.id,
            order=1,
            english_text="Hello",
            korean_text="안녕",
        )
        db.session.add_all([self.word, self.story])
        db.session.flush()
        assign_scope(self.student)
        db.session.commit()
        self.client = self.app.test_client()
        self.sign_in(self.master)

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()

    def sign_in(self, account, client=None):
        g.pop("_login_user", None)
        client = client or self.client
        with client.session_transaction() as session:
            session.clear()
            session["_user_id"] = str(account.id)
            session["_fresh"] = True
            session["school_csrf"] = "school-test-csrf"
            session["auth_csrf"] = "auth-test-csrf"

    def post(self, path, **data):
        if (
            path == "/school/accounts"
            and data.get("role", "student") == "student"
            and data.get("existing") != "1"
        ):
            data.setdefault("grade", "초등:1")
            data.setdefault("phone", "01000000000")
            data.setdefault("parent_phone", "01000009000")
        return self.client.post(path, data={"csrf_token": "school-test-csrf", **data})

    def save(self, domain="voca", score=90, **extra):
        payload = {
            "speaking_score": score,
            "english_writing_score": score,
            "korean_writing_score": score,
        }
        payload["vocabulary_id" if domain == "voca" else "story_id"] = (
            self.word.id if domain == "voca" else self.story.id
        )
        payload.update(extra)
        return self.client.post(
            f"/{domain}/save_progress",
            json=payload,
            headers={"X-CSRF-Token": "school-test-csrf"},
        )

    def test_master_can_read_own_students_but_not_another_organization(self):
        self.assertEqual(
            self.client.get(f"/school/students/{self.student.id}").status_code, 200
        )
        self.sign_in(self.other_master)
        self.assertEqual(
            self.client.get(f"/school/students/{self.student.id}").status_code, 404
        )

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
            "학생 하나의 학습현황",
            "초등 1학년",
            "최근 접속",
            "2026-11-08 12:20",
            "learning-course-box",
            "VOCA",
            "Village",
            "Bible",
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

    def test_admin_lands_on_churches_and_master_cannot_access_other_church_list(self):
        self.sign_in(self.admin)
        html = self.client.get("/school/").get_data(as_text=True)
        self.assertNotIn("school-role-guide", html)
        self.assertIn("교회 1", html)
        self.assertIn("교회 2", html)
        self.assertNotIn('name="password"', html)
        self.sign_in(self.master)
        self.assertEqual(self.client.get("/school/?tab=organizations").status_code, 403)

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

    def test_grade_query_defaults_to_students_grade_and_never_changes_saved_scope(self):
        self.student.grade = 2
        scope = db.session.get(LearningScope, self.student.id)
        before = scope.catalog_json
        db.session.commit()
        self.sign_in(self.student)
        html = self.client.get("/auth/profile").get_data(as_text=True)
        self.assertIn("학생 하나의 학습현황", html)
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
        self.assertIn("2 / 2페이지", html)
        self.assertNotIn("<script>alert(1)</script>", html)
        self.assertNotIn("<img src=x onerror=alert(1)>", html)

    def test_migration_is_idempotent_and_never_resets_accounts_or_progress(self):
        before = User.query.count()
        runner = self.app.test_cli_runner()
        self.assertEqual(runner.invoke(args=["init-school"]).exit_code, 0)
        self.assertEqual(runner.invoke(args=["init-school"]).exit_code, 0)
        self.assertEqual(User.query.count(), before)

    def test_migration_preserves_old_completion_without_fabricating_attempt_history(
        self,
    ):
        student_id = self.student.id
        word_id = self.word.id
        db.session.add(
            UserProgress(
                user_id=self.student.id,
                vocabulary_id=self.word.id,
                status=2,
                total_score=90,
            )
        )
        db.session.commit()
        runner = self.app.test_cli_runner()
        self.assertEqual(
            runner.invoke(args=["init-school", "--assign-existing-scopes"]).exit_code, 0
        )
        self.assertEqual(LearningRecord.query.count(), 0)
        self.assertEqual(LearningCompletion.query.one().source, "legacy_state")
        self.student = db.session.get(User, student_id)
        self.word = db.session.get(Vocabulary, word_id)
        self.sign_in(self.student)
        self.save(score=10)
        self.assertEqual(
            next(
                area
                for area in summary(self.student)["areas"]
                if area["domain"] == "voca"
            )["done"],
            1,
        )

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

    def test_randomized_word_position_matches_saved_session_order(self):
        self.sign_in(self.student)
        with self.client.session_transaction() as session:
            session[f"level_{self.level.id}_words"] = [99999, self.word.id]
        self.save()
        self.assertEqual(LearningRecord.query.one().item_number, 2)

    def test_all_school_tables_explicitly_use_innodb_on_mysql(self):
        from sqlalchemy.dialects import mysql
        from sqlalchemy.schema import CreateTable

        for model in SCHOOL_MODELS:
            self.assertIn(
                "ENGINE=InnoDB",
                str(CreateTable(model.__table__).compile(dialect=mysql.dialect())),
            )

    def test_mysql_scope_column_accepts_large_curriculum_snapshots(self):
        from sqlalchemy.dialects import mysql
        from sqlalchemy.schema import CreateTable

        self.assertIn(
            "catalog_json MEDIUMTEXT NOT NULL",
            str(CreateTable(LearningScope.__table__).compile(dialect=mysql.dialect())),
        )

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
            "is_admin": "1",
            "role": "master",
        }
        response = self.client.post("/auth/register", data=data)
        self.assertEqual(response.status_code, 302)
        account = User.query.filter_by(username="public-student").one()
        self.assertFalse(account.is_admin)
        self.assertIsNone(Membership.query.filter_by(user_id=account.id).first())
        self.assertIsNotNone(db.session.get(LearningScope, account.id))


class SchoolConcurrencyTests(unittest.TestCase):
    def test_only_one_registration_claims_the_last_student_seat(self):
        with tempfile.TemporaryDirectory(prefix="vic-school-concurrency-") as folder:
            app = isolated_app("sqlite:///" + folder + "/test.sqlite3")
            with app.app_context():
                db.create_all()
                administrator = user("concurrent-admin", True)
                owner = user("concurrent-master")
                org = create_organization(
                    administrator, "동시 등록", "group", "class1", owner
                )
                org.student_limit = 1
                db.session.commit()
                owner_id, org_id = owner.id, org.id
            barrier = Barrier(2)

            def register(index):
                with app.app_context():
                    actor = db.session.get(User, owner_id)
                    barrier.wait(timeout=5)
                    try:
                        add_account(
                            actor,
                            org_id,
                            f"concurrent-{index}",
                            "동시 학생",
                            "1234",
                            "student",
                            grade="초등:1",
                            phone="01000000000",
                        )
                        db.session.commit()
                        return True
                    except ValueError:
                        db.session.rollback()
                        return False
                    finally:
                        db.session.remove()

            with ThreadPoolExecutor(max_workers=2) as executor:
                results = list(executor.map(register, [1, 2]))
            self.assertEqual(sorted(results), [False, True])
            with app.app_context():
                self.assertEqual(
                    Membership.query.filter_by(
                        organization_id=org_id, role="student"
                    ).count(),
                    1,
                )
                db.session.remove()
                db.engine.dispose()


if __name__ == "__main__":
    unittest.main()
