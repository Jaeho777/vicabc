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
from app.extensions import db
from app.models.user import User
from app.services.profile import ProfileValidationError, save_profile_name
from app.services.profile_forms import profile_csrf_token, validate_profile_csrf_token
from app.services.school_security import csrf_token, validate_csrf, enabled
from urllib.parse import urlsplit
from flask import session


auth_bp = Blueprint("auth", __name__, url_prefix="/auth")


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

        try:
            username = validate_username(username)
            validate_password(password)
            full_name = validate_profile_name(full_name)
            age, grade = int(age), int(grade)
            if (
                not 1 <= age <= 120
                or not 1 <= grade <= 13
                or not church
                or not gender
                or not parent_phone
            ):
                raise ValueError("필수 가입 정보를 확인해주세요.")
        except (TypeError, ValueError) as error:
            flash(
                (
                    str(error)
                    if isinstance(error, ValueError)
                    else "필수 가입 정보를 확인해주세요."
                ),
                "danger",
            )
            return render_template("auth/register.html"), 400

        # 비밀번호 확인
        # 비밀번호 확인
        if password != confirm_password:
            flash("비밀번호가 일치하지 않습니다.", "danger")
            return render_template("auth/register.html")

        # 사용자 이름 중복 확인
        from app.services.school_accounts import find_account

        existing_user = find_account(username)
        if existing_user:
            flash("이미 사용 중인 아이디입니다.", "danger")
            return render_template("auth/register.html", csrf_token=csrf_token("auth"))

        # 이메일 중복 확인 (이메일이 제공된 경우)
        if email:
            existing_email = User.query.filter_by(email=email).first()
            if existing_email:
                flash("이미 사용 중인 이메일입니다.", "danger")
                return render_template("auth/register.html")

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

    return render_template("auth/register.html", csrf_token=csrf_token("auth"))


@auth_bp.route("/logout")
@login_required
def logout():
    logout_user()
    session.clear()
    return redirect(url_for("auth.login"))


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
            profile_name=profile_name,
            profile_error=profile_error,
            **school_context,
        ),
        status,
    )
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.vary.add("Cookie")
    return response
