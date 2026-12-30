"""Synthetic notice application and in-memory PPTX fixtures, without test cases."""

import io
import tempfile
import unittest
import zipfile
from pathlib import Path

from flask import Flask, g
from jinja2 import ChoiceLoader, DictLoader

from app.extensions import db, login_manager
from app.models.notice import Notice
from app.models.user import User
from app.routes import main_bp
from app.routes.auth import auth_bp


def presentation_bytes(extra_members=None):
    """Build a small, internally consistent PPTX package without dependencies."""
    members = {
        "[Content_Types].xml": (
            '<?xml version="1.0" encoding="UTF-8"?>'
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
            '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
            '<Default Extension="xml" ContentType="application/xml"/>'
            '<Override PartName="/ppt/presentation.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.presentationml.presentation.main+xml"/>'
            '<Override PartName="/ppt/slides/slide1.xml" '
            'ContentType="application/vnd.openxmlformats-officedocument.presentationml.slide+xml"/>'
            "</Types>"
        ),
        "_rels/.rels": (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
            'Target="ppt/presentation.xml"/></Relationships>'
        ),
        "ppt/presentation.xml": (
            '<p:presentation xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main" '
            'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
            '<p:sldIdLst><p:sldId id="256" r:id="rId1"/></p:sldIdLst>'
            '<p:sldSz cx="9144000" cy="6858000"/><p:notesSz cx="6858000" cy="9144000"/>'
            "</p:presentation>"
        ),
        "ppt/_rels/presentation.xml.rels": (
            '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
            '<Relationship Id="rId1" '
            'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/slide" '
            'Target="slides/slide1.xml"/></Relationships>'
        ),
        "ppt/slides/slide1.xml": (
            '<p:sld xmlns:p="http://schemas.openxmlformats.org/presentationml/2006/main">'
            "<p:cSld><p:spTree/></p:cSld></p:sld>"
        ),
    }
    members.update(extra_members or {})
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_STORED) as archive:
        for name, content in members.items():
            archive.writestr(name, content)
    return output.getvalue()


class NoticeFixture(unittest.TestCase):
    def setUp(self):
        self.upload_directory = tempfile.TemporaryDirectory(prefix="vic-notice-test-")
        self.app = Flask("app")
        self.app.config.update(
            TESTING=True,
            SECRET_KEY="notice-tests-only-secret",
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            NOTICE_UPLOAD_DIR=self.upload_directory.name,
            NOTICE_MAX_ATTACHMENT_BYTES=20 * 1024 * 1024,
        )
        # Keep the actual notice templates while isolating unrelated navigation.
        self.app.jinja_loader = ChoiceLoader(
            [
                DictLoader({"base.html": "{% block content %}{% endblock %}"}),
                self.app.jinja_loader,
            ]
        )
        db.init_app(self.app)
        login_manager.init_app(self.app)
        self.app.register_blueprint(auth_bp)
        self.app.register_blueprint(main_bp)
        # The shared menu links to every subject; only its addresses are needed.
        for endpoint in (
            "admin.admin", "exam.voca_index", "exam.math_index", "voca.index",
            "story.story_exam_index", "story.index", "village.exam", "village.index",
        ):
            self.app.add_url_rule(
                "/__test/" + endpoint.replace(".", "/"),
                endpoint=endpoint,
                view_func=lambda: "unused test endpoint",
            )
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.admin = self.make_user("notice-admin", is_admin=True)
        self.student = self.make_user("notice-student", is_admin=False)
        db.session.add_all([self.admin, self.student])
        db.session.commit()
        self.client = self.app.test_client()
        self.sign_in(self.admin)

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.context.pop()
        self.upload_directory.cleanup()

    @staticmethod
    def make_user(username, is_admin):
        return User(
            username=username,
            password_hash="unused-test-password-hash",
            full_name="공지 테스트",
            gender="기타",
            age=15,
            church="테스트",
            grade=1,
            parent_phone="01000000000",
            security_question="테스트",
            security_answer="테스트",
            is_admin=is_admin,
        )

    def sign_in(self, user):
        g.pop("_login_user", None)
        with self.client.session_transaction() as session:
            session.clear()
            session["_user_id"] = str(user.id)
            session["_fresh"] = True
            session["notice_csrf_token"] = "notice-test-csrf"

    def post_notice(self, url="/notices/new", filename=None, content=None, **fields):
        data = {
            "title": "수학 학습 안내",
            "body": "이번 주 수업 자료입니다.",
            "csrf_token": "notice-test-csrf",
        }
        data.update(fields)
        if filename is not None:
            data["attachment"] = (
                io.BytesIO(presentation_bytes() if content is None else content),
                filename,
            )
        return self.client.post(url, data=data, content_type="multipart/form-data")

    def create_notice(self, filename="수학 수업자료.pptx"):
        response = self.post_notice(filename=filename)
        self.assertEqual(response.status_code, 302)
        self.assertEqual(Notice.query.count(), 1)
        return Notice.query.one()

    def stored_files(self):
        return [path for path in Path(self.upload_directory.name).rglob("*") if path.is_file()]
