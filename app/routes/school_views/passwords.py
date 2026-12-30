"""Authenticated password changes; never disclose stored credentials."""

from flask import abort, redirect, request, session, url_for
from flask_login import current_user, login_required

from app.models.school import TeacherApplication
from app.services.school_accounts import audit, find_account
from app.services.school_security import (
    role,
    rotate_sessions,
    system_admin,
    validate_csrf,
    validate_password,
)

from app.routes.auth import render_profile

from .dashboard import render_dashboard
from .shared import commit_action


@login_required
def password_change():
    validate_csrf()
    user = current_user._get_current_object()
    if not user.check_password(request.form.get("current_password", "")):
        return render_profile(
            user,
            password_errors={"current_password": "현재 비밀번호가 맞지 않아요."},
            status=400,
        )
    version = None

    def apply():
        nonlocal version
        new_password = validate_password(
            request.form.get("password"), staff=role(current_user) != "student"
        )
        current_user.set_password(new_password)
        version = rotate_sessions(current_user)
        audit(current_user, "own_password_changed", target_id=current_user.id)

    _, status = commit_action(
        apply, "비밀번호를 변경했습니다. 다른 기기의 로그인은 해제됩니다."
    )
    if status == 200:
        session["auth_version"] = version
        return redirect(url_for("auth.profile"), code=303)
    return render_profile(user, status=status)


@login_required
def admin_password():
    validate_csrf()
    if not system_admin(current_user):
        abort(403)
    target = find_account(request.form.get("username", ""))
    if not target or target.id == current_user.id:
        abort(
            400,
            "다른 계정의 아이디를 확인해주세요. 본인 비밀번호는 마이페이지에서 변경합니다.",
        )

    def apply():
        validate_password(
            request.form.get("password"),
            staff=role(target) != "student"
            or TeacherApplication.query.filter_by(user_id=target.id).first()
            is not None,
        )
        target.set_password(request.form["password"])
        rotate_sessions(target)
        audit(current_user, "admin_password_reset", target_id=target.id)

    _, status = commit_action(
        apply,
        "새 비밀번호를 설정하고 기존 로그인을 해제했습니다. 대상자에게 직접 전달해주세요.",
    )
    return render_dashboard(status)
