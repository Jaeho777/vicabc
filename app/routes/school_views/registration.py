"""Church/account registration, teacher limits and student assignment."""

from flask import abort, redirect, request, url_for
from flask_login import current_user, login_required

from app.services.school_accounts import (
    add_account,
    assign_student,
    create_organization,
    find_account,
    set_teacher_limit,
)
from app.services.school_activity import assign_scope
from app.services.school_security import role, system_admin, validate_csrf

from .dashboard import render_dashboard
from .shared import commit_action, organization_id, require_staff


@login_required
def organization_create():
    validate_csrf()
    if not system_admin(current_user):
        abort(403)

    def apply():
        owner_username = request.form.get("master_username", "").strip()
        owner = find_account(owner_username) if owner_username else None
        if owner_username and owner is None:
            raise ValueError("가입된 총관리교사 아이디를 확인해주세요.")
        return create_organization(
            current_user,
            request.form.get("name"),
            request.form.get("kind"),
            request.form.get("plan"),
            owner,
        )

    org, status = commit_action(
        apply,
        "교회를 등록했습니다. 총관리교사 미지정 교회는 전체관리자만 관리합니다.",
    )
    if org:
        return redirect(
            url_for("school.dashboard", tab="organizations", organization_id=org.id),
            code=303,
        )
    return render_dashboard(status)


@login_required
def account_create():
    require_staff()
    validate_csrf()
    org_id = organization_id()
    if not org_id:
        abort(400)
    account_role = request.form.get("role", "student")
    if account_role not in ("teacher", "student") or (
        role(current_user) == "teacher" and account_role != "student"
    ):
        abort(403)
    existing = request.form.get("existing") == "1"

    def create():
        user = add_account(
            current_user,
            org_id,
            request.form.get("username"),
            request.form.get("full_name"),
            request.form.get("password") if not existing else None,
            account_role,
            request.form.get("teacher_id", type=int),
            existing,
            grade=request.form.get("grade"),
            phone=request.form.get("phone"),
            parent_phone=request.form.get("parent_phone", ""),
        )
        if account_role == "student":
            assign_scope(user)
            if not existing:
                from app.services.student_grades import reset_grade_year

                reset_grade_year(user)
        return user

    user, status = commit_action(
        create,
        "가입된 계정을 연결했습니다. 기존 비밀번호와 이름은 변경하지 않았습니다."
        if existing
        else "계정을 등록했습니다. 입력한 아이디와 초기 비밀번호를 본인에게 전달해 주세요.",
    )
    if user:
        return redirect(
            (
                url_for(
                    "school.student_detail",
                    user_id=user.id,
                    edit=1 if existing else None,
                )
                + ("#student-details" if existing else "")
                if account_role == "student"
                else url_for("school.dashboard", tab="teachers", organization_id=org_id)
            ),
            code=303,
        )
    return render_dashboard(status)


@login_required
def student_assign():
    require_staff()
    validate_csrf()
    _, status = commit_action(
        lambda: assign_student(
            current_user,
            organization_id(),
            request.form.get("student_id", type=int),
            request.form.get("teacher_id", type=int),
        ),
        "학생 배정을 변경했습니다.",
    )
    return render_dashboard(status)


@login_required
def teacher_limit():
    require_staff()
    validate_csrf()
    _, status = commit_action(
        lambda: set_teacher_limit(
            current_user,
            organization_id(),
            request.form.get("teacher_id", type=int),
            request.form.get("limit", type=int, default=-1),
        ),
        "교사별 학생 한도를 변경했습니다.",
    )
    return render_dashboard(status)
