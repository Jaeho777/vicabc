"""Read-only directory queries shared by management pages and profile context."""

from sqlalchemy import func, or_

from app.extensions import db
from app.models.school import LoginRecord, Membership, Organization
from app.models.user import User
from app.services.school_security import TEACHING_ROLES


def organization_counts(org):
    members = Membership.query.filter_by(organization_id=org.id, active=True).all()
    return {
        "teachers": sum(m.role in TEACHING_ROLES for m in members),
        "regular_teachers": sum(m.role == "teacher" for m in members),
        "students": sum(m.role == "student" for m in members),
        "teacher_limit": org.teacher_limit,
        "student_limit": org.student_limit,
    }


def church_cards(organizations, query):
    """Filter only visible cards; keep the global organization switcher intact."""
    visible = (
        Organization.query.outerjoin(User, Organization.master_user_id == User.id)
        .filter(
            or_(
                Organization.name.contains(query, autoescape=True),
                func.lower(User.username).contains(query.lower(), autoescape=True),
                User.full_name.contains(query, autoescape=True),
            )
        )
        .order_by(Organization.id)
        .all()
        if query
        else organizations
    )
    # Aggregate once, not one count query per church or per student.
    used = {
        (organization_id, member_role): count
        for organization_id, member_role, count in db.session.query(
            Membership.organization_id, Membership.role, func.count(Membership.id)
        )
        .filter(
            Membership.active.is_(True),
            Membership.organization_id.in_([org.id for org in visible]),
        )
        .group_by(Membership.organization_id, Membership.role)
        .all()
    }
    owners = {
        user.id: user
        for user in User.query.filter(
            User.id.in_([org.master_user_id for org in visible])
        ).all()
    }
    return [
        {
            "organization": org,
            "owner": owners.get(org.master_user_id),
            "teachers": sum(used.get((org.id, role), 0) for role in TEACHING_ROLES),
            "students": used.get((org.id, "student"), 0),
        }
        for org in visible
    ]


def latest_logins(students):
    if not students:
        return {}
    return {
        user_id: latest
        for user_id, latest in db.session.query(
            LoginRecord.user_id, func.max(LoginRecord.logged_in_at)
        )
        .filter(LoginRecord.user_id.in_([student.user_id for student in students]))
        .group_by(LoginRecord.user_id)
        .all()
    }
