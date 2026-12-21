"""Render the role-scoped directory, filters and registration forms."""

from flask import abort, make_response, redirect, render_template, request, url_for
from flask_login import current_user, login_required
from sqlalchemy.orm import joinedload

from app.extensions import db
from app.models.school import Membership, Organization, TeacherApplication
from app.services.account_search import filter_roster, search_accounts
from app.services.school_accounts import PLANS
from app.services.school_activity import roster_learning_briefs
from app.services.school_directory import (
    church_cards,
    latest_logins,
    organization_counts,
)
from app.services.school_security import TEACHING_ROLES, membership, role, system_admin
from app.services.student_grades import synchronize_grades
from app.services.student_registration import GRADE_OPTIONS

from .context import profile_context
from .shared import organization_id, require_staff


@login_required
def dashboard():
    require_staff()
    return render_dashboard()


def render_dashboard(status=200):
    staff_role = role(current_user)
    organizations = (
        Organization.query.order_by(Organization.id).all()
        if staff_role == "admin"
        else []
    )
    org_id = organization_id()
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
        [m for m in members if m.role in TEACHING_ROLES]
        if staff_role != "teacher"
        else []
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
    roster_source = (
        students if tab == "students" else teachers if tab == "teachers" else []
    )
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
    organization_cards = (
        church_cards(organizations, church_query)
        if staff_role == "admin" and tab == "organizations"
        else []
    )
    student_logins = latest_logins(students) if tab == "students" else {}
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
                {
                    key: request.form.get(key, "")
                    for key in (
                        "name",
                        "plan",
                        "master_username",
                        "username",
                        "full_name",
                        "grade",
                        "phone",
                        "parent_phone",
                        "teacher_id",
                        "student_id",
                        "limit",
                    )
                }
                if status >= 400
                else {
                    "name": request.args.get("draft_name", "")[:100],
                    "plan": request.args.get("draft_plan", ""),
                }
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
