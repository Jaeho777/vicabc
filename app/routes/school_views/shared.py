"""Request guards, private response headers and transactional form handling."""

from flask import abort, current_app, flash, request
from flask_login import current_user
from sqlalchemy.exc import SQLAlchemyError

from app.extensions import db
from app.services.school_security import membership, role, system_admin


def limit_form_size():
    if request.method == "POST":
        request.max_content_length = 16 * 1024


def private_response(response):
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "same-origin"
    response.vary.add("Cookie")
    return response


def require_staff():
    if role(current_user) not in ("admin", "master", "teacher"):
        abort(403)


def organization_id():
    if system_admin(current_user):
        return request.values.get("organization_id", type=int)
    member = membership(current_user)
    return member.organization_id if member else None


def commit_action(action, message):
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
