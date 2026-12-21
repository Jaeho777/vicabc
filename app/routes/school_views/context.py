"""Shared school navigation and profile context, without registering routes."""

from urllib.parse import urlencode

from flask import request, url_for

from app.models.school import TeacherApplication
from app.services.school_activity import korean_time
from app.services.school_directory import organization_counts
from app.services.school_security import ROLE_LABELS, csrf_token, membership, role
from app.services.student_registration import grade_label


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


def profile_context(user):
    member = membership(user)
    staff_role = role(user)
    position = {
        "admin": "전체 관리자",
        "student": "학생",
        "teacher": (
            f"{member.organization.name} {user.full_name} {ROLE_LABELS['teacher']}"
            if member
            else ROLE_LABELS["teacher"]
        ),
        "master": f"{member.organization.name} {ROLE_LABELS['master']}"
        if member
        else ROLE_LABELS["master"],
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
            {
                "label": management[0],
                "description": management[1],
                "url": url_for("school.dashboard"),
            }
            if management
            else None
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
