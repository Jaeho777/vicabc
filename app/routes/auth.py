# app/routes/auth.py (처음 부분만 수정)
from flask import (
    Blueprint,
    current_app,
    make_response,
    render_template,
    redirect,
    url_for,
    flash,
    request,
)
from flask_login import login_user, logout_user, current_user, login_required
from sqlalchemy.exc import SQLAlchemyError
from app.extensions import db, login_manager
from app.models.user import User
from app.services.profile import ProfileValidationError, save_profile_name
from app.services.profile_forms import profile_csrf_token, validate_profile_csrf_token
from app.services.school_security import csrf_token, validate_csrf, enabled
from urllib.parse import urlsplit
from flask import session


auth_bp = Blueprint("auth", __name__, url_prefix="/auth")
login_manager.login_message = "로그인이 필요해요."


@auth_bp.context_processor
def auth_form_security():
    return {"auth_csrf_token": lambda: csrf_token("auth")}


@auth_bp.before_request
def limit_auth_form_size():
    if request.method == "POST":
        request.max_content_length = 16 * 1024


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    if request.method == "POST":
        validate_csrf("auth")
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")
        if len(username) > 80 or len(password) > 128:
            return "아이디 또는 비밀번호 길이를 확인해주세요.", 400
        throttle = None
        if enabled():
            from app.services.login_throttle import begin_attempt

            throttle, retry_after = begin_attempt(username)
            if retry_after:
                db.session.rollback()
                response = make_response(
                    "로그인 시도가 많습니다. 잠시 후 다시 시도해주세요.", 429
                )
                response.headers["Retry-After"] = str(retry_after)
                return response
        user = User.query.filter_by(username=username).first()

        if user and user.check_password(password):
            if throttle:
                throttle.attempts = 0
            if enabled():
                from app.models.school import AccountSecurity, LoginRecord, Membership

                member = Membership.query.filter_by(user_id=user.id).first()
                if member and not member.active:
                    flash(
                        "사용이 중지된 계정입니다. 담당 교사에게 문의해주세요.",
                        "danger",
                    )
                    return (
                        render_template(
                            "auth/login.html", csrf_token=csrf_token("auth")
                        ),
                        403,
                    )
                db.session.add(LoginRecord(user_id=user.id))
                db.session.commit()
                security = db.session.get(AccountSecurity, user.id)
                version = security.session_version if security else None
            else:
                version = None
            session.clear()
            login_user(user)
            if version:
                session["auth_version"] = version
            next_page = request.args.get("next")
            safe_next = (
                next_page
                and next_page.startswith("/")
                and not next_page.startswith("//")
                and not urlsplit(next_page).netloc
                and "\\" not in next_page
            )
            return redirect(next_page if safe_next else url_for("main.index"))
        else:
            if throttle:
                db.session.commit()
            flash("아이디 또는 비밀번호가 올바르지 않습니다.", "danger")

    return render_template("auth/login.html", csrf_token=csrf_token("auth"))


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    if current_user.is_authenticated:
        return redirect(url_for("main.index"))

    if request.method == "POST":
        validate_csrf("auth")
        username = request.form.get("username", "").strip().lower()
        email = request.form.get("email", "")
        if email.strip() == "":
            email = None
        password = request.form.get("password")
        confirm_password = request.form.get("confirm_password")
        full_name = request.form.get("full_name")
        gender = request.form.get("gender")
        age = request.form.get("age")
        church = request.form.get("church")
        school = request.form.get("school")
        grade = request.form.get("grade")
        phone = request.form.get("phone")
        parent_phone = request.form.get("parent_phone")
        security_question = request.form.get("security_question")
        security_answer = request.form.get("security_answer")

        from app.services.school_security import validate_username, validate_password
        from app.services.profile import validate_profile_name

        def again(field, error, status=400):
            # Show the message at its own field; everything typed except passwords stays.
            return (
                render_template("auth/register.html", error_field=field, error=str(error)),
                status,
            )

        for field, check in (
            ("username", validate_username),
            ("password", validate_password),
            ("full_name", validate_profile_name),
        ):
            try:
                checked = check(request.form.get(field, "") if field != "username" else username)
            except (TypeError, ValueError) as error:
                return again(field, error)
            if field == "username":
                username = checked
            elif field == "full_name":
                full_name = checked
        if password != confirm_password:
            return again("confirm_password", "비밀번호가 일치하지 않습니다.")
        if not gender:
            return again("gender", "성별을 골라 주세요.")
        try:
            age = int(age)
        except (TypeError, ValueError):
            age = 0
        if not 1 <= age <= 120:
            return again("age", "나이를 1~120 사이의 숫자로 입력해 주세요.")
        try:
            grade = int(grade)
        except (TypeError, ValueError):
            grade = 0
        if not 1 <= grade <= 13:
            return again("grade", "학년을 골라 주세요.")
        if not church:
            return again("church", "소속 교회를 입력해 주세요.")
        if not parent_phone:
            return again("parent_phone", "부모님 연락처를 입력해 주세요.")
        if not request.form.get("agree"):
            return again("agree", "개인정보 수집 및 이용에 동의해야 가입할 수 있어요.")

        from app.services.school_accounts import find_account

        if find_account(username):
            return again("username", "이미 사용 중인 아이디입니다.", 409)
        if email and User.query.filter_by(email=email).first():
            return again("email", "이미 사용 중인 이메일입니다.", 409)

        new_user = User(
            username=username,
            email=email,
            full_name=full_name,
            gender=gender,
            age=age,
            church=church,
            school=school,
            grade=grade,
            phone=phone,
            parent_phone=parent_phone,
            security_question=security_question,
            security_answer=security_answer,
        )
        if 1 <= grade <= 6:
            new_user.education_level = "초등"
        elif 7 <= grade <= 9:
            new_user.education_level, new_user.grade = "중등", grade - 6
        elif 10 <= grade <= 12:
            new_user.education_level, new_user.grade = "고등", grade - 9
        else:
            new_user.education_level, new_user.grade = "기타", 0
        new_user.set_password(password)
        db.session.add(new_user)
        try:
            if enabled():
                from app.services.school_activity import assign_scope

                db.session.flush()
                assign_scope(new_user)
                from app.services.student_grades import reset_grade_year

                reset_grade_year(new_user)
            db.session.commit()
        except SQLAlchemyError:
            db.session.rollback()
            flash(
                "가입 정보를 저장하지 못했습니다. 아이디·이메일 중복을 확인해주세요.",
                "danger",
            )
            return render_template("auth/register.html"), 409

        flash("회원가입이 완료되었습니다. 로그인해주세요.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html")


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("main.index"))


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    # Security-question answers and hidden form steps are not proof of identity.
    # Until verified out-of-band recovery exists, only authorized managers may
    # reset students; signed-in users must supply their current password.
    return render_template("auth/recovery_help.html"), (
        400 if request.method == "POST" else 200
    )


@auth_bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    """Let a signed-in user edit their own display name, and nothing else."""
    user = current_user._get_current_object()
    profile_name = user.full_name
    profile_error = None
    status = 200

    if request.method == "POST":
        request.max_content_length = 8192
        validate_profile_csrf_token()
        profile_name = request.form.get("full_name", "")
        try:
            save_profile_name(user, profile_name)
        except ProfileValidationError as error:
            profile_error = str(error)
            status = 400
        except SQLAlchemyError:
            current_app.logger.error("Could not save the profile display name.")
            profile_error = "이름을 저장하지 못했습니다. 잠시 후 다시 시도해주세요."
            status = 503
        else:
            flash("이름을 변경했습니다.", "success")
            return redirect(url_for("auth.profile"), code=303)

    return render_profile(user, profile_name, profile_error, status=status)


def render_profile(user, profile_name=None, profile_error=None, password_errors=None, status=200):
    """The signed-in user's page, also shown again when one of its forms fails."""
    school_context = {}
    if enabled():
        from app.services.school_activity import selected_grade, selected_village_grade, summary
        from app.routes.school import profile_context

        school_context = profile_context(user)
        school_context["activity"] = summary(
            user, grade=selected_grade(), village_grade=selected_village_grade()
        )
    response = make_response(
        render_template(
            "auth/profile.html",
            csrf_token=profile_csrf_token(),
            profile_name=user.full_name if profile_name is None else profile_name,
            profile_error=profile_error,
            password_errors=password_errors or {},
            **school_context,
        ),
        status,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.vary.add("Cookie")
    return response
