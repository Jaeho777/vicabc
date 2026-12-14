"""Server-side authorization and session-bound CSRF for school operations."""

import hmac
import re
import secrets
from datetime import datetime

from flask import abort, current_app, request, session

from app.extensions import db
from app.models.school import AccountSecurity, Membership


ROLE_LABELS = {
    "admin": "전체관리자", "master": "총관리자 교사",
    "teacher": "일반교사", "student": "학생",
}
TEACHING_ROLES = ("master", "teacher")


def enabled():
    return "school" in current_app.blueprints


def csrf_token(scope="school"):
    key = f"{scope}_csrf"
    if not session.get(key):
        session[key] = secrets.token_urlsafe(32)
    return session[key]


def validate_csrf(scope="school"):
    expected = session.get(f"{scope}_csrf")
    supplied = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if (
        not isinstance(expected, str)
        or not isinstance(supplied, str)
        or not hmac.compare_digest(expected.encode(), supplied.encode())
    ):
        abort(400, "요청을 확인할 수 없습니다. 화면을 새로고침해주세요.")


def system_admin(user):
    return bool(user.is_authenticated and user.is_admin and user.admin_type == "A")


def membership(user):
    if not user.is_authenticated:
        return None
    return Membership.query.filter_by(user_id=user.id).first()


def role(user):
    if system_admin(user):
        return "admin"
    member = membership(user)
    return member.role if member and member.active else "student"


def can_view_student(actor, student):
    if actor.id == student.id or system_admin(actor):
        return True
    manager, target = membership(actor), membership(student)
    if (
        not manager
        or not manager.active
        or not target
        or not target.active
        or target.role != "student"
    ):
        return False
    if manager.organization_id != target.organization_id:
        return False
    return manager.role == "master" or (manager.role == "teacher" and target.teacher_id == actor.id)


def validate_username(value):
    value = (value or "").strip().lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_.-]{2,79}", value):
        raise ValueError("아이디는 영문 소문자·숫자·밑줄·점·하이픈 3~80자로 입력해주세요.")
    return value


def validate_password(value, staff=False):
    minimum = 10 if staff else 4
    if not isinstance(value, str) or not minimum <= len(value) <= 128 or value.isspace():
        raise ValueError(f"비밀번호는 {minimum}~128자로 입력해주세요.")
    return value


def rotate_sessions(user):
    security = db.session.get(AccountSecurity, user.id)
    version = secrets.token_hex(24)
    if security:
        security.session_version = version
        security.changed_at = datetime.utcnow()
    else:
        db.session.add(AccountSecurity(user_id=user.id, session_version=version))
    return version


def session_is_valid(user):
    member = membership(user)
    if member and not member.active:
        return False
    security = db.session.get(AccountSecurity, user.id)
    return security is None or session.get("auth_version") == security.session_version
