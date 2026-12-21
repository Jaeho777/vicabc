"""Shared isolated Flask application, school accounts and request helpers."""

import os
import unittest

from flask import Flask, g

from app.extensions import db, login_manager
from app.models import (
    Chapter,
    Level,
    Story,
    User,
    Vocabulary,
)
from app.routes import main_bp
from app.routes.admin import admin_bp
from app.routes.auth import auth_bp
from app.routes.exam import exam_bp
from app.routes.story import story_bp
from app.routes.village import village_bp
from app.routes.voca import voca_bp
from app.school_setup import register_school
from app.services.school_accounts import (
    add_account,
    create_organization,
)
from app.services.school_activity import assign_scope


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


class SchoolFixture(unittest.TestCase):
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
