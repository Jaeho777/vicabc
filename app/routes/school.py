"""Stable school blueprint entrypoint; handlers live in school_views.

Keep existing URLs, endpoint names and integration imports unchanged.
HTTP handlers depend on services; services never import these routes.
"""

from flask import Blueprint

from app.services.school_directory import organization_counts  # Compatibility export.
from .school_views.applications import teacher_apply
from .school_views.context import profile_context  # Used by school_setup and auth.
from .school_views.dashboard import dashboard
from .school_views.passwords import admin_password, password_change
from .school_views.registration import (
    account_create,
    organization_create,
    student_assign,
    teacher_limit,
)
from .school_views.shared import limit_form_size, private_response
from .school_views.students import (
    student_detail,
    student_details_update,
    student_history,
    student_password,
    student_scope,
)

__all__ = ["school_bp", "profile_context", "organization_counts"]

school_bp = Blueprint("school", __name__, url_prefix="/school")
school_bp.before_request(limit_form_size)
school_bp.after_request(private_response)

# Explicit registration avoids circular imports and hidden registration side effects.
for rule, view, methods in (
    ("/", dashboard, ["GET"]),
    ("/organizations", organization_create, ["POST"]),
    ("/accounts", account_create, ["POST"]),
    ("/assign", student_assign, ["POST"]),
    ("/teacher-limit", teacher_limit, ["POST"]),
    ("/students/<int:user_id>", student_detail, ["GET"]),
    ("/students/<int:user_id>/details", student_details_update, ["POST"]),
    ("/students/<int:user_id>/history", student_history, ["GET"]),
    ("/students/<int:user_id>/password", student_password, ["POST"]),
    ("/students/<int:user_id>/scope", student_scope, ["POST"]),
    ("/password", password_change, ["POST"]),
    ("/admin-password", admin_password, ["POST"]),
    ("/apply", teacher_apply, ["GET", "POST"]),
):
    school_bp.add_url_rule(rule, view_func=view, methods=methods)
