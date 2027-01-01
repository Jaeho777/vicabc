"""Authorized student detail, contacts, history and fixed learning scope."""

from flask import abort, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models.school import LearningRecord, LoginRecord
from app.models.user import User
from app.services.grade_curriculum import UNIT_PLACEMENT, curriculum_entry
from app.services.school_accounts import (
    audit,
    reset_student_password,
    update_student_details,
)
from app.services.school_activity import (
    assign_scope,
    selected_grade,
    selected_village_grade,
    summary,
)
from app.services.school_security import (
    can_view_student,
    membership,
    role,
    validate_csrf,
)
from app.services.student_grades import synchronize_grades
from app.services.student_registration import GRADE_OPTIONS

from .context import profile_context
from .shared import commit_action, require_staff


@login_required
def student_detail(user_id):
    user = db.session.get(User, user_id)
    if not user or not can_view_student(current_user, user):
        abort(404)
    if synchronize_grades([user]):
        db.session.commit()
    return _student_page(user)


def _student_page(user, status=200, details_open=False):
    days = request.args.get("days", 30, type=int)
    if days not in (7, 30, 90):
        abort(400)
    return (
        render_template(
            "school/student.html",
            student=user,
            student_member=membership(user),
            activity=summary(
                user,
                days,
                grade=selected_grade(),
                village_grade=selected_village_grade(),
            ),
            can_manage=current_user.id != user.id
            and role(current_user) in ("admin", "master", "teacher"),
            grade_options=GRADE_OPTIONS,
            details_open=details_open or request.args.get("edit") == "1",
            detail_values=request.form if status >= 400 else {},
            **profile_context(current_user),
        ),
        status,
    )


@login_required
def student_details_update(user_id):
    require_staff()
    validate_csrf()
    user = db.session.get(User, user_id)
    if not user or not can_view_student(current_user, user):
        abort(404)
    _, status = commit_action(
        lambda: update_student_details(
            current_user,
            user,
            request.form.get("grade"),
            request.form.get("phone"),
            request.form.get("parent_phone", ""),
        ),
        "학년과 학생·학부모 연락처를 저장했습니다.",
    )
    return (
        redirect(
            url_for("school.student_detail", user_id=user.id) + "#student-details",
            code=303,
        )
        if status == 200
        else _student_page(user, status, True)
    )


def record_course(item):
    """Show a saved course as "3학년 1과"; the stored record is not changed."""
    entry = curriculum_entry({"domain": item.domain, "stage": item.stage})
    number = entry.get("curriculum_number")
    if item.domain not in ("voca", "village") or number not in UNIT_PLACEMENT:
        return item.stage
    return f"{UNIT_PLACEMENT[number][0]}학년 {(number - 1) % 4 + 1}과"


@login_required
def student_history(user_id):
    user = db.session.get(User, user_id)
    if not user or not can_view_student(current_user, user):
        abort(404)
    kind = request.args.get("kind", "learning")
    if kind not in ("learning", "login"):
        abort(400)
    model = LearningRecord if kind == "learning" else LoginRecord
    order = model.recorded_at if kind == "learning" else model.logged_in_at
    page = (
        model.query.filter_by(user_id=user_id)
        .order_by(order.desc(), model.id.desc())
        .paginate(
            page=request.args.get("page", 1, type=int), per_page=50, error_out=True
        )
    )
    return render_template(
        "school/history.html",
        student=user,
        page=page,
        kind=kind,
        record_course=record_course,
        **profile_context(current_user),
    )


@login_required
def student_password(user_id):
    validate_csrf()
    user = db.session.get(User, user_id)
    if not user:
        abort(404)
    _, status = commit_action(
        lambda: reset_student_password(
            current_user, user, request.form.get("password")
        ),
        "학생 비밀번호를 재설정했습니다. 기존 로그인 세션은 해제됩니다.",
    )
    if status != 200:
        return (
            "비밀번호를 변경하지 못했습니다. 이전 화면에서 안내를 확인해주세요.",
            status,
        )
    return redirect(url_for("school.student_detail", user_id=user.id), code=303)


@login_required
def student_scope(user_id):
    validate_csrf()
    user = db.session.get(User, user_id)
    if (
        not user
        or current_user.id == user.id
        or not can_view_student(current_user, user)
    ):
        abort(404)

    def apply():
        assign_scope(user)
        audit(current_user, "learning_scope_assigned", target_id=user.id)

    _, status = commit_action(
        apply, "현재 교육과정을 이 학생의 고정 학습 범위로 지정했습니다."
    )
    return (
        redirect(url_for("school.student_detail", user_id=user.id), code=303)
        if status == 200
        else ("범위를 저장하지 못했습니다.", status)
    )
