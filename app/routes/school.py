"""Role-scoped school pages. Every write uses CSRF and one DB transaction."""

import secrets
from urllib.parse import urlencode

from flask import (
    Blueprint,
    abort,
    current_app,
    flash,
    make_response,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from flask_login import current_user, login_required
from sqlalchemy import func, or_
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.school import (
    Membership,
    Organization,
    TeacherApplication,
    LearningRecord,
    LoginRecord,
)
from app.models.user import User
from app.services.profile import validate_profile_name
from app.services.school_accounts import (
    PLANS,
    add_account,
    assign_student,
    audit,
    create_organization,
    find_account,
    reset_student_password,
    set_teacher_limit,
    update_student_details,
)
from app.services.school_activity import (
    assign_scope,
    korean_time,
    roster_learning_briefs,
    selected_grade,
    selected_village_grade,
    summary,
)
from app.services.student_registration import GRADE_OPTIONS, grade_label
from app.services.student_grades import synchronize_grades
from app.services.account_search import filter_roster, search_accounts
from app.services.school_security import (
    ROLE_LABELS,
    TEACHING_ROLES,
    can_view_student,
    csrf_token,
    membership,
    role,
    rotate_sessions,
    system_admin,
    validate_csrf,
    validate_password,
    validate_username,
)


school_bp = Blueprint("school", __name__, url_prefix="/school")


def village_grade_url(grade):
    """Keep only supported lookup filters, on the current authorized page."""
    filters = {"village_grade": grade}
    for key, allowed in (
        ("grade", tuple(map(str, range(1, 7)))),
        ("days", ("7", "30", "90")),
    ):
        value = request.args.get(key)
        if value in allowed:
            filters[key] = value
    return f"{request.path}?{urlencode(filters)}#village-learning"


@school_bp.before_request
def limit_form_size():
    if request.method == "POST":
        request.max_content_length = 16 * 1024


@school_bp.after_request
def private_response(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.vary.add("Cookie")
    return response


def profile_context(user):
    member = membership(user)
    staff_role = role(user)
    position = {
        "admin": "전체 관리자",
        "student": "학생",
        "teacher": (
            f"{member.organization.name} {user.full_name} {ROLE_LABELS['teacher']}"
            if member else ROLE_LABELS['teacher']
        ),
        "master": f"{member.organization.name} {ROLE_LABELS['master']}" if member else ROLE_LABELS['master'],
    }[staff_role]
    counts = None
    if member and member.role == "master":
        counts = organization_counts(member.organization)
    application = (
        TeacherApplication.query.filter_by(user_id=user.id, approved=False).first()
        if not member
        else None
    )
    management = {
        "admin": ("전체 관리", "교회·교사·학생 등록과 학습현황을 관리합니다."),
        "master": ("교회 관리", "소속 교사와 학생의 계정·학습현황을 관리합니다."),
        "teacher": ("담당 학생 관리", "담당 학생을 등록하고 학습현황을 확인합니다."),
    }.get(staff_role)
    return {
        "school_enabled": True,
        "school_role": role(user),
        "school_role_labels": ROLE_LABELS,
        "school_management": (
            {"label": management[0], "description": management[1],
             "url": url_for("school.dashboard")}
            if management else None
        ),
        "school_member": member,
        "school_application": application,
        "school_counts": counts,
        "school_token": csrf_token(),
        "korean_time": korean_time,
        "village_grade_url": village_grade_url,
        "grade_label": grade_label,
        "school_position": position,
        "school_page_title": (
            f"교사 {user.full_name} 관리페이지"
            if staff_role == "teacher"
            else (
                f"{member.organization.name} {ROLE_LABELS['master']}"
                if member and staff_role == "master"
                else "전체 관리"
            )
        ),
    }


def organization_counts(org):
    members = Membership.query.filter_by(organization_id=org.id, active=True).all()
    return {
        "teachers": sum(m.role in TEACHING_ROLES for m in members),
        "regular_teachers": sum(m.role == "teacher" for m in members),
        "students": sum(m.role == "student" for m in members),
        "teacher_limit": org.teacher_limit,
        "student_limit": org.student_limit,
    }


def _staff():
    if role(current_user) not in ("admin", "master", "teacher"):
        abort(403)


def _org_id():
    if system_admin(current_user):
        return request.values.get("organization_id", type=int)
    member = membership(current_user)
    return member.organization_id if member else None


def _finish(action, message):
    try:
        result = action()
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        flash(str(error), "danger")
        return None, 400
    except SQLAlchemyError:
        db.session.rollback()
        current_app.logger.warning("School operation failed; transaction rolled back.")
        flash(
            "저장하지 못했습니다. 아이디 중복 또는 동시 요청 여부를 확인하고 다시 시도해주세요.",
            "danger",
        )
        return None, 409
    flash(message, "success")
    return result, 200


@school_bp.route("/")
@login_required
def dashboard():
    _staff()
    return _dashboard()


def _dashboard(status=200):
    staff_role = role(current_user)
    organizations = (
        Organization.query.order_by(Organization.id).all()
        if staff_role == "admin"
        else []
    )
    org_id = _org_id()
    # The first organization is a GET-only convenience, never an implicit write target.
    if request.method == "GET" and not org_id and organizations:
        org_id = organizations[0].id
    org = db.session.get(Organization, org_id) if org_id else None
    if (
        org
        and not system_admin(current_user)
        and membership(current_user).organization_id != org.id
    ):
        abort(403)
    members = (
        Membership.query.options(joinedload(Membership.user))
        .filter_by(organization_id=org.id)
        .all()
        if org
        else []
    )
    students = [
        m
        for m in members
        if m.role == "student"
        and (staff_role != "teacher" or m.teacher_id == current_user.id)
    ]
    if synchronize_grades([m.user for m in students]):
        db.session.commit()
    teachers = (
        [m for m in members if m.role in TEACHING_ROLES] if staff_role != "teacher" else []
    )
    tab = request.args.get(
        "tab", "organizations" if staff_role == "admin" else "students"
    )
    if request.method == "GET" and tab == "settings":
        # Preserve old bookmarks, without keeping a settings tab or hidden writes.
        if staff_role == "teacher":
            abort(403)
        return redirect(
            url_for(
                "school.dashboard",
                tab="organizations" if staff_role == "admin" else "teachers",
                organization_id=org.id if org else None,
                setup=request.args.get("setup"),
            ),
            code=303,
        )
    if request.method == "POST":
        # Choose the response from the action, not a caller-supplied navigation field.
        tab = {
            "school.organization_create": "organizations",
            "school.admin_password": "organizations",
            "school.teacher_limit": "teachers",
        }.get(request.endpoint, "students")
        if (
            request.endpoint == "school.account_create"
            and request.form.get("role") == "teacher"
        ):
            tab = "teachers"
    if tab not in ("students", "teachers", "organizations"):
        abort(400)
    if tab == "organizations" and staff_role != "admin":
        abort(403)
    if staff_role == "teacher" and tab != "students":
        abort(403)
    roster_query = request.args.get("member_q", "").strip()[:100]
    roster_source = students if tab == "students" else teachers if tab == "teachers" else []
    roster_entries = filter_roster(roster_source, roster_query, org.name if org else "")
    editor = request.args.get("form") if request.method == "GET" else None
    if status >= 400 and request.endpoint == "school.account_create":
        editor = "new"
    if editor in ("new", "link", "search"):
        # Old search bookmarks now open registration, never a second workflow.
        editor = "new"
    else:
        editor = None
    if tab == "organizations":
        editor = None
    setup = request.args.get("setup") == "1" or (
        status >= 400 and request.endpoint == "school.organization_create"
    )
    church_query = request.args.get("church_q", "").strip()[:100]
    organization_cards = []
    if staff_role == "admin" and tab == "organizations":
        # Keep the global switcher intact; search filters only the church cards.
        visible_organizations = (
            Organization.query.outerjoin(User, Organization.master_user_id == User.id).filter(
                or_(
                    Organization.name.contains(church_query, autoescape=True),
                    func.lower(User.username).contains(church_query.lower(), autoescape=True),
                    User.full_name.contains(church_query, autoescape=True),
                )
            ).order_by(Organization.id).all()
            if church_query else organizations
        )
        # Aggregate once, not one count query per church or per student.
        used = {
            (oid, member_role): count
            for oid, member_role, count in db.session.query(
                Membership.organization_id, Membership.role, func.count(Membership.id)
            )
            .filter(
                Membership.active.is_(True),
                Membership.organization_id.in_([o.id for o in visible_organizations]),
            )
            .group_by(Membership.organization_id, Membership.role)
            .all()
        }
        owners = {
            u.id: u
            for u in User.query.filter(
                User.id.in_([entry.master_user_id for entry in visible_organizations])
            ).all()
        }
        organization_cards = [
            {
                "organization": entry,
                "owner": owners.get(entry.master_user_id),
                "teachers": sum(used.get((entry.id, teaching_role), 0) for teaching_role in TEACHING_ROLES),
                "students": used.get((entry.id, "student"), 0),
            }
            for entry in visible_organizations
        ]
    student_logins = (
        {
            user_id: latest
            for user_id, latest in db.session.query(
                LoginRecord.user_id, func.max(LoginRecord.logged_in_at)
            )
            .filter(LoginRecord.user_id.in_([m.user_id for m in students]))
            .group_by(LoginRecord.user_id)
            .all()
        }
        if tab == "students" and students
        else {}
    )
    return make_response(
        render_template(
            "school/dashboard.html",
            org=org,
            counts=organization_counts(org) if org else None,
            organizations=organizations,
            applications=(
                TeacherApplication.query.filter_by(approved=False).all()
                if staff_role == "admin"
                else []
            ),
            students=students,
            teachers=teachers,
            roster_entries=roster_entries,
            roster_total=len(roster_source),
            roster_query=roster_query,
            plans=PLANS,
            tab=tab,
            editor=editor,
            owner_query=request.values.get(
                "owner_q", request.form.get("master_username", "")
            ).strip()[:80],
            owner_candidates=(
                search_accounts(
                    current_user,
                    None,
                    "master",
                    request.values.get(
                        "owner_q", request.form.get("master_username", "")
                    ),
                )
                if setup and staff_role == "admin"
                else []
            ),
            setup=setup,
            # Never pass submitted passwords/CSRF tokens back to a template.
            form_values=(
                {key: request.form.get(key, "") for key in (
                    "name", "plan", "master_username", "username", "full_name",
                    "grade", "phone", "parent_phone", "teacher_id", "student_id", "limit",
                )}
                if status >= 400
                else {"name": request.args.get("draft_name", "")[:100],
                      "plan": request.args.get("draft_plan", "")}
            ),
            teacher_names={m.user_id: m.user.full_name for m in teachers},
            grade_options=GRADE_OPTIONS,
            student_logins=student_logins,
            student_briefs=(
                roster_learning_briefs([m.user for m in students])
                if tab == "students"
                else {}
            ),
            organization_cards=organization_cards,
            church_query=church_query,
            teacher_counts={
                teacher.user_id: sum(
                    m.active and m.teacher_id == teacher.user_id for m in students
                )
                for teacher in teachers
            },
            **profile_context(current_user),
        ),
        status,
    )


@school_bp.route("/organizations", methods=["POST"])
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

    org, status = _finish(
        apply,
        "교회를 등록했습니다. 총관리교사 미지정 교회는 전체관리자만 관리합니다.",
    )
    if org:
        return redirect(
            url_for("school.dashboard", tab="organizations", organization_id=org.id),
            code=303,
        )
    return _dashboard(status)


@school_bp.route("/accounts", methods=["POST"])
@login_required
def account_create():
    _staff()
    validate_csrf()
    org_id = _org_id()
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

    user, status = _finish(
        create,
        "가입된 계정을 연결했습니다. 기존 비밀번호와 이름은 변경하지 않았습니다."
        if existing
        else "계정을 등록했습니다. 입력한 아이디와 초기 비밀번호를 본인에게 전달해 주세요.",
    )
    if user:
        return redirect(
            (
                url_for("school.student_detail", user_id=user.id, edit=1 if existing else None)
                + ("#student-details" if existing else "")
                if account_role == "student"
                else url_for("school.dashboard", tab="teachers", organization_id=org_id)
            ),
            code=303,
        )
    return _dashboard(status)


@school_bp.route("/assign", methods=["POST"])
@login_required
def student_assign():
    _staff()
    validate_csrf()
    _, status = _finish(
        lambda: assign_student(
            current_user,
            _org_id(),
            request.form.get("student_id", type=int),
            request.form.get("teacher_id", type=int),
        ),
        "학생 배정을 변경했습니다.",
    )
    return _dashboard(status)


@school_bp.route("/teacher-limit", methods=["POST"])
@login_required
def teacher_limit():
    _staff()
    validate_csrf()
    _, status = _finish(
        lambda: set_teacher_limit(
            current_user,
            _org_id(),
            request.form.get("teacher_id", type=int),
            request.form.get("limit", type=int, default=-1),
        ),
        "교사별 학생 한도를 변경했습니다.",
    )
    return _dashboard(status)


@school_bp.route("/students/<int:user_id>")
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
            activity=summary(
                user, days, grade=selected_grade(),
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


@school_bp.route("/students/<int:user_id>/details", methods=["POST"])
@login_required
def student_details_update(user_id):
    _staff()
    validate_csrf()
    user = db.session.get(User, user_id)
    if not user or not can_view_student(current_user, user):
        abort(404)
    _, status = _finish(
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


@school_bp.route("/students/<int:user_id>/history")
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
        **profile_context(current_user),
    )


@school_bp.route("/students/<int:user_id>/password", methods=["POST"])
@login_required
def student_password(user_id):
    validate_csrf()
    user = db.session.get(User, user_id)
    if not user:
        abort(404)
    _, status = _finish(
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


@school_bp.route("/students/<int:user_id>/scope", methods=["POST"])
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

    _, status = _finish(
        apply, "현재 교육과정을 이 학생의 고정 학습 범위로 지정했습니다."
    )
    return (
        redirect(url_for("school.student_detail", user_id=user.id), code=303)
        if status == 200
        else ("범위를 저장하지 못했습니다.", status)
    )


@school_bp.route("/password", methods=["POST"])
@login_required
def password_change():
    validate_csrf()
    if not current_user.check_password(request.form.get("current_password", "")):
        abort(400, "현재 비밀번호가 일치하지 않습니다.")
    version = None

    def apply():
        nonlocal version
        new_password = validate_password(
            request.form.get("password"), staff=role(current_user) != "student"
        )
        current_user.set_password(new_password)
        version = rotate_sessions(current_user)
        audit(current_user, "own_password_changed", target_id=current_user.id)

    _, status = _finish(
        apply, "비밀번호를 변경했습니다. 다른 기기의 로그인은 해제됩니다."
    )
    if status == 200:
        session["auth_version"] = version
        return redirect(url_for("auth.profile"), code=303)
    return "비밀번호를 변경하지 못했습니다. 이전 화면의 안내를 확인해주세요.", status


@school_bp.route("/admin-password", methods=["POST"])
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

    _, status = _finish(
        apply,
        "새 비밀번호를 설정하고 기존 로그인을 해제했습니다. 대상자에게 직접 전달해주세요.",
    )
    return _dashboard(status)


@school_bp.route("/apply", methods=["GET", "POST"])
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

        _, status = _finish(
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
