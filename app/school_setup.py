"""Explicit migration command and shared integration for production/tests."""

import click
from sqlalchemy import text, inspect
from flask import request
from flask_login import current_user

from app.extensions import db
from app.models.school import SCHOOL_MODELS, Membership, TeacherApplication
from app.models.user import User
from app.models.village_course_attempt import VillageCourseAttempt
from app.routes.school import school_bp, profile_context
from app.services.school_activity import (
    assign_scope,
    catalog,
    korean_time,
    preserve_completion,
)
from app.services.school_security import csrf_token, validate_csrf
from app.services.student_grades import synchronize_grades


def _batches(query, model):
    """Close each read cursor before nested writes (also safe on MySQL)."""
    last_id = 0
    while True:
        rows = query.filter(model.id > last_id).order_by(model.id).limit(100).all()
        if not rows:
            return
        yield from rows
        last_id = rows[-1].id


def register_school(app):
    from app.services.voca_audio import voca_audio_path, voca_preview_path, voca_audio_credit, voca_playback_rate

    app.register_blueprint(school_bp)
    app.jinja_env.globals.update(voca_audio_path=voca_audio_path, voca_preview_path=voca_preview_path,
                                voca_audio_credit=voca_audio_credit, voca_playback_rate=voca_playback_rate)
    app.jinja_env.filters["korean_time"] = korean_time

    @app.context_processor
    def school_navigation():
        if current_user.is_authenticated:
            return profile_context(current_user)
        return {"school_enabled": True, "school_token": csrf_token()}

    @app.before_request
    def protect_learning_writes():
        if current_user.is_authenticated:
            from app.services.school_security import role

            if role(current_user) == "student" and synchronize_grades(
                [current_user._get_current_object()]
            ):
                db.session.commit()
        if (
            request.endpoint
            in ("voca.save_progress", "story.save_progress", "village.save_progress")
            and request.method == "POST"
        ):
            if current_user.is_authenticated:
                validate_csrf()

    @app.cli.command("init-school")
    @click.option(
        "--assign-existing-scopes",
        is_flag=True,
        help="현재 학습 목록을 기존 학생의 고정 범위로 저장합니다.",
    )
    def init_school(assign_existing_scopes):
        """Create additive tables only; never reset users or legacy progress."""
        if db.engine.dialect.name in ("mysql", "mariadb"):
            rows = db.session.execute(
                text(
                    "SELECT TABLE_NAME, ENGINE FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = DATABASE() AND TABLE_NAME IN ('users', 'user_progress', 'story_progress', 'village_progress')"
                )
            ).all()
            if any(engine.upper() != "INNODB" for _, engine in rows):
                raise click.ClickException(
                    "기존 계정·학습 테이블이 InnoDB가 아닙니다. 백업 후 DB 운영자 확인이 필요합니다. 자동 변환하지 않았습니다."
                )
        # App startup/preflight SELECTs may already own a REPEATABLE READ
        # snapshot. DDL uses another connection; discard the old snapshot first
        # or MySQL may raise 1412 when the new tables are read on that session.
        db.session.remove()
        db.metadata.create_all(
            db.engine,
            tables=[model.__table__ for model in SCHOOL_MODELS]
            + [VillageCourseAttempt.__table__],
        )
        if db.engine.dialect.name in ("mysql", "mariadb"):
            owner_column = next(
                c for c in inspect(db.engine).get_columns("school_organizations")
                if c["name"] == "master_user_id"
            )
            if not owner_column["nullable"]:
                owner_type = owner_column["type"].compile(dialect=db.engine.dialect)
                with db.engine.begin() as connection:
                    connection.execute(text(
                        "ALTER TABLE school_organizations MODIFY COLUMN master_user_id "
                        + owner_type + " NULL"
                    ))
            column = next(
                c
                for c in inspect(db.engine).get_columns("school_learning_scopes")
                if c["name"] == "catalog_json"
            )
            if column["type"].__class__.__name__.upper() not in (
                "MEDIUMTEXT",
                "LONGTEXT",
            ):
                with db.engine.begin() as connection:
                    connection.execute(
                        text(
                            "ALTER TABLE school_learning_scopes MODIFY COLUMN catalog_json MEDIUMTEXT NOT NULL"
                        )
                    )
        db.session.remove()
        from app.models.user_progress import UserProgress
        from app.models.story_progress import StoryProgress

        for progress in _batches(UserProgress.query.filter_by(status=2), UserProgress):
            preserve_completion(
                progress.user_id, "voca", progress.vocabulary_id, "legacy_state"
            )
        for progress in _batches(
            StoryProgress.query.filter_by(status=2), StoryProgress
        ):
            preserve_completion(
                progress.user_id, "story", progress.story_id, "legacy_state"
            )
        if assign_existing_scopes:
            entries = catalog()
            users = (
                User.query.outerjoin(Membership, Membership.user_id == User.id)
                .outerjoin(TeacherApplication, TeacherApplication.user_id == User.id)
                .filter(
                    User.is_admin.is_(False),
                    db.or_(Membership.id.is_(None), Membership.role == "student"),
                    TeacherApplication.id.is_(None),
                )
            )
            for user in _batches(users, User):
                assign_scope(user, entries)
        # Establish this school year's baseline without retroactive promotions.
        eligible = (
            User.query.outerjoin(Membership, Membership.user_id == User.id)
            .outerjoin(TeacherApplication, TeacherApplication.user_id == User.id)
            .filter(
                User.is_admin.is_(False),
                TeacherApplication.id.is_(None),
                db.or_(Membership.id.is_(None), Membership.role == "student"),
            )
        )
        for user in _batches(eligible, User):
            synchronize_grades([user])
        db.session.commit()
        click.echo(
            "학교 관리 테이블 준비 완료. 기존 계정·학습 기록은 변경하지 않았습니다."
        )

    @app.cli.command("promote-students")
    @click.option(
        "--dry-run", is_flag=True, help="변경 결과를 계산한 뒤 모두 rollback합니다."
    )
    def promote_students(dry_run):
        """Daily cron + login catch-up; first run never guesses old grade years."""
        users = (
            User.query.outerjoin(Membership, Membership.user_id == User.id)
            .outerjoin(TeacherApplication, TeacherApplication.user_id == User.id)
            .filter(
                User.is_admin.is_(False),
                TeacherApplication.id.is_(None),
                db.or_(Membership.id.is_(None), Membership.role == "student"),
            )
        )
        changed = 0
        for user in _batches(users, User):
            changed += synchronize_grades([user])
        if dry_run:
            db.session.rollback()
        else:
            db.session.commit()
        click.echo(
            f"학년 기준 초기화·진급 {changed}명" + (" (미저장)" if dry_run else "")
        )
