"""Organization/account mutations. Callers commit once; failures roll back."""

import secrets

from flask import abort
from sqlalchemy import func, select, update

from app.extensions import db
from app.models.school import Membership, Organization, SchoolAudit, TeacherApplication
from app.models.user import User
from app.services.profile import validate_profile_name
from app.services.student_registration import normalize_phone, student_details
from app.services.school_security import (
    TEACHING_ROLES,
    membership,
    system_admin,
    validate_password,
    validate_username,
    rotate_sessions,
)


PLANS = {"class1": (2, 15), "class2": (5, 40), "class3": (10, 50)}


def audit(actor, action, organization_id=None, target_id=None):
    # Deliberately do not accept free-form metadata or credentials.
    db.session.add(
        SchoolAudit(
            actor_id=actor.id,
            action=action,
            organization_id=organization_id,
            target_id=target_id,
        )
    )


def locked_organization(organization_id):
    # A real UPDATE serializes quota mutations on InnoDB AND SQLite. Membership
    # locking reads below avoid stale REPEATABLE READ snapshots after waiting.
    result = db.session.execute(
        update(Organization)
        .where(Organization.id == organization_id)
        .values(revision=Organization.revision + 1)
    )
    if result.rowcount != 1:
        abort(404)
    return db.session.execute(
        select(Organization)
        .where(Organization.id == organization_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()


def members_locked(org):
    return list(
        db.session.execute(
            select(Membership)
            .where(Membership.organization_id == org.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalars()
    )


def manager_organization(actor, organization_id):
    if system_admin(actor):
        return locked_organization(organization_id)
    member = membership(actor)
    if (
        not member
        or not member.active
        or member.role not in ("master", "teacher")
        or member.organization_id != organization_id
    ):
        abort(403)
    return locked_organization(organization_id)


def find_account(username):
    return User.query.filter(
        func.lower(User.username) == username.strip().lower()
    ).first()


def create_organization(actor, name, kind, plan, owner):
    if not system_admin(actor):
        abort(403)
    name = validate_profile_name(name)
    if kind not in ("individual", "group") or plan not in PLANS:
        raise ValueError("가입 유형과 인원 구분을 확인해주세요.")
    if owner is None and kind != "group":
        raise ValueError("개인 교사는 총관리교사를 지정해주세요.")
    if owner is not None and (owner.is_admin or membership(owner)):
        raise ValueError("소속이 없는 일반 계정만 마스터로 지정할 수 있습니다.")
    teachers, students = PLANS[plan]
    org = Organization(
        name=name,
        kind=kind,
        plan=plan,
        master_user_id=owner.id if owner else None,
        teacher_limit=teachers,
        student_limit=students,
    )
    db.session.add(org)
    db.session.flush()
    if owner is not None:
        db.session.add(
            Membership(
                user_id=owner.id,
                organization_id=org.id,
                role="master",
                student_limit=students,
            )
        )
        owner.is_admin, owner.admin_type = False, None
        application = TeacherApplication.query.filter_by(user_id=owner.id).first()
        if application:
            application.approved = True
    audit(actor, "organization_created", org.id, owner.id if owner else None)
    return org


def _teacher_for(org, teacher_id, members):
    if not teacher_id:
        return None
    return next(
        (
            m
            for m in members
            if m.user_id == teacher_id and m.role in TEACHING_ROLES and m.active
        ),
        None,
    )


def _check_student_seat(org, members, teacher, excluded_id=None):
    students = [
        m
        for m in members
        if m.role == "student" and m.active and m.user_id != excluded_id
    ]
    if len(students) >= org.student_limit:
        raise ValueError("단체의 학생 등록 한도를 모두 사용했습니다.")
    if (
        teacher
        and sum(m.teacher_id == teacher.user_id for m in students)
        >= teacher.student_limit
    ):
        raise ValueError("해당 교사의 학생 등록 한도를 모두 사용했습니다.")


def add_account(
    actor,
    organization_id,
    username,
    full_name,
    password,
    account_role,
    teacher_id=None,
    existing=False,
    *,
    grade=None,
    phone=None,
    parent_phone=None,
):
    org = manager_organization(actor, organization_id)
    actor_member = membership(actor)
    if account_role not in ("teacher", "student"):
        abort(403)
    if not system_admin(actor) and actor_member.role == "teacher":
        if account_role != "student":
            abort(403)
        teacher_id = actor.id  # Never trust a teacher's submitted assignee.
    members = members_locked(org)
    teacher = _teacher_for(org, teacher_id, members)
    if teacher_id and not teacher:
        raise ValueError("같은 소속의 활성 교사만 배정할 수 있습니다.")
    if account_role == "teacher":
        if sum(m.role == "teacher" and m.active for m in members) >= org.teacher_limit:
            raise ValueError("교사 등록 한도를 모두 사용했습니다.")
    else:
        _check_student_seat(org, members, teacher)
    username = validate_username(username)
    user = find_account(username)
    if existing:
        if not user or membership(user) or user.is_admin:
            raise ValueError("소속이 없는 기존 계정만 등록할 수 있습니다.")
    else:
        if user:
            raise ValueError("이미 사용 중인 아이디입니다.")
        full_name = validate_profile_name(full_name)
        validate_password(password, staff=account_role == "teacher")
        if account_role == "student":
            details = student_details(grade, phone, parent_phone)
        else:
            details = {"phone": normalize_phone(phone)} if phone else {}
        user = User(
            username=username,
            full_name=full_name,
            gender="미입력",
            age=0,
            church=org.name,
            grade=details.get("grade", 0),
            education_level=details.get("education_level"),
            phone=details.get("phone"),
            parent_phone=details.get("parent_phone", ""),
            security_question="관리자에게 재설정 요청",
            security_answer=secrets.token_urlsafe(32),
        )
        user.set_password(password)
        db.session.add(user)
        db.session.flush()
    user.is_admin, user.admin_type = False, None
    db.session.add(
        Membership(
            user_id=user.id,
            organization_id=org.id,
            role=account_role,
            teacher_id=teacher_id if account_role == "student" else None,
            student_limit=min(30, org.student_limit),
        )
    )
    application = TeacherApplication.query.filter_by(user_id=user.id).first()
    if application and account_role == "teacher":
        application.approved = True
    audit(actor, "account_linked" if existing else "account_created", org.id, user.id)
    return user


def assign_student(actor, organization_id, student_id, teacher_id):
    org = manager_organization(actor, organization_id)
    if not system_admin(actor) and membership(actor).role != "master":
        abort(403)
    members = members_locked(org)
    student = next(
        (
            m
            for m in members
            if m.user_id == student_id and m.role == "student" and m.active
        ),
        None,
    )
    if not student:
        abort(404)
    teacher = _teacher_for(org, teacher_id, members)
    if teacher_id and not teacher:
        raise ValueError("같은 소속의 활성 교사를 선택해주세요.")
    _check_student_seat(org, members, teacher, excluded_id=student_id)
    student.teacher_id = teacher_id
    audit(actor, "student_assigned", org.id, student_id)


def set_teacher_limit(actor, organization_id, teacher_id, limit):
    org = manager_organization(actor, organization_id)
    if not system_admin(actor) and membership(actor).role != "master":
        abort(403)
    members = members_locked(org)
    teacher = _teacher_for(org, teacher_id, members)
    if not teacher:
        abort(404)
    used = sum(
        m.role == "student" and m.active and m.teacher_id == teacher_id for m in members
    )
    if not used <= limit <= org.student_limit:
        raise ValueError(
            f"교사 한도는 현재 배정 인원({used}명) 이상, 단체 한도({org.student_limit}명) 이하로 설정해주세요."
        )
    teacher.student_limit = limit
    audit(actor, "teacher_limit_changed", org.id, teacher_id)


def reset_student_password(actor, student, password):
    from app.services.school_security import can_view_student

    member = membership(student)
    if (
        not member
        or member.role != "student"
        or actor.id == student.id
        or not can_view_student(actor, student)
    ):
        abort(403)
    manager_organization(actor, member.organization_id)
    validate_password(password)
    student.set_password(password)
    rotate_sessions(student)
    audit(actor, "student_password_reset", member.organization_id, student.id)


def update_student_details(actor, student, grade, phone, parent_phone):
    from app.services.school_security import can_view_student
    from app.services.student_grades import reset_grade_year

    member = membership(student)
    if (
        not member
        or member.role != "student"
        or actor.id == student.id
        or not can_view_student(actor, student)
    ):
        abort(404)
    manager_organization(actor, member.organization_id)
    student = db.session.execute(
        select(User)
        .where(User.id == student.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    ).scalar_one()
    details = student_details(grade, phone, parent_phone)
    if (student.education_level, student.grade) != (
        details["education_level"],
        details["grade"],
    ):
        reset_grade_year(student)
    for key, value in details.items():
        setattr(student, key, value)
    audit(actor, "student_details_updated", member.organization_id, student.id)
