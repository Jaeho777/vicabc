"""Bounded, authorized registered-ID search. Never exposes contact/password data."""

from flask import abort
from sqlalchemy import func

from app.models.school import Membership
from app.models.user import User
from app.services.school_security import ROLE_LABELS, membership, system_admin
from app.services.student_registration import grade_label


def filter_roster(members, query, organization_name=""):
    """Search only already-authorized rows and explicitly public roster fields."""
    terms = (query or "").casefold().split()
    if not terms:
        return list(members)
    matched = []
    for member in members:
        fields = (
            member.user.full_name, member.user.username, organization_name,
            ROLE_LABELS.get(member.role, ""),
            grade_label(member.user) if member.role == "student" else "",
        )
        text = " ".join(str(value or "") for value in fields).casefold()
        compact = "".join(text.split())
        if all(term in text or term in compact for term in terms):
            matched.append(member)
    return matched


def search_accounts(actor, organization, account_role, query):
    if account_role not in ("master", "teacher", "student"):
        abort(400)
    if not system_admin(actor):
        member = membership(actor)
        if (
            not member
            or not member.active
            or not organization
            or member.organization_id != organization.id
            or member.role not in ("master", "teacher")
            or account_role == "master"
            or (member.role == "teacher" and account_role != "student")
        ):
            abort(403)
    query = (query or "").strip().lower()
    if len(query) < 3 or len(query) > 80:
        return []
    return (
        User.query.outerjoin(Membership, Membership.user_id == User.id)
        .filter(
            User.is_admin.is_(False),
            Membership.id.is_(None),
            func.lower(User.username).startswith(query, autoescape=True),
        )
        .order_by(User.username)
        .limit(10)
        .all()
    )
