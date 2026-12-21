"""Public teacher application: registration does not grant staff privileges."""

import secrets

from flask import redirect, render_template, request, url_for
from flask_login import current_user

from app.extensions import db
from app.models.school import TeacherApplication
from app.models.user import User
from app.services.profile import validate_profile_name
from app.services.school_accounts import find_account
from app.services.school_security import (
    csrf_token,
    validate_csrf,
    validate_password,
    validate_username,
)

from .shared import commit_action


def teacher_apply():
    if current_user.is_authenticated:
        return redirect(url_for("auth.profile"))
    if request.method == "POST":
        validate_csrf("auth")

        def create():
            kind = request.form.get("kind")
            if kind not in ("individual", "group"):
                raise ValueError("개인 교사 또는 단체 가입을 선택해주세요.")
            username = validate_username(request.form.get("username"))
            if find_account(username):
                raise ValueError("이미 사용 중인 아이디입니다.")
            password = validate_password(request.form.get("password"), staff=True)
            name = validate_profile_name(request.form.get("full_name"))
            organization_name = validate_profile_name(
                request.form.get("organization_name")
            )
            user = User(
                username=username,
                full_name=name,
                gender="미입력",
                age=0,
                church=organization_name,
                grade=13,
                parent_phone="",
                security_question="관리자에게 재설정 요청",
                security_answer=secrets.token_urlsafe(32),
            )
            user.set_password(password)
            db.session.add(user)
            db.session.flush()
            db.session.add(
                TeacherApplication(
                    user_id=user.id, kind=kind, organization_name=organization_name
                )
            )

        _, status = commit_action(
            create,
            "가입 신청을 받았습니다. 로그인은 가능하며, 소속·교사·마스터 권한은 관리자가 승인합니다.",
        )
        if status == 200:
            return redirect(url_for("auth.login"), code=303)
        return (
            render_template("school/apply.html", csrf_token=csrf_token("auth")),
            status,
        )
    return render_template("school/apply.html", csrf_token=csrf_token("auth"))
