"""Additive school tables. Existing account and learning tables stay intact."""

from datetime import datetime

from app.extensions import db
from sqlalchemy.dialects.mysql import MEDIUMTEXT


class Organization(db.Model):
    __tablename__ = "school_organizations"
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    kind = db.Column(db.String(12), nullable=False)
    plan = db.Column(db.String(10), nullable=False)
    master_user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), unique=True, nullable=True
    )
    teacher_limit = db.Column(db.Integer, nullable=False)
    student_limit = db.Column(db.Integer, nullable=False)
    revision = db.Column(db.Integer, nullable=False, default=0)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (
        db.CheckConstraint(
            "teacher_limit >= 0 AND student_limit >= 0", name="ck_school_limits"
        ),
    )


class Membership(db.Model):
    __tablename__ = "school_memberships"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False
    )
    organization_id = db.Column(
        db.Integer, db.ForeignKey("school_organizations.id"), nullable=False, index=True
    )
    role = db.Column(db.String(10), nullable=False)
    teacher_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), nullable=True, index=True
    )
    student_limit = db.Column(db.Integer, nullable=False, default=30)
    active = db.Column(db.Boolean, nullable=False, default=True)
    user = db.relationship("User", foreign_keys=[user_id])
    organization = db.relationship("Organization")
    __table_args__ = (
        db.CheckConstraint(
            "role IN ('master', 'teacher', 'student')", name="ck_school_role"
        ),
        db.CheckConstraint("student_limit >= 0", name="ck_teacher_student_limit"),
    )


class TeacherApplication(db.Model):
    __tablename__ = "school_teacher_applications"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), unique=True, nullable=False
    )
    kind = db.Column(db.String(12), nullable=False)
    organization_name = db.Column(db.String(100), nullable=False)
    approved = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    user = db.relationship("User")


class AccountSecurity(db.Model):
    __tablename__ = "school_account_security"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    session_version = db.Column(db.String(64), nullable=False)
    changed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class LoginRecord(db.Model):
    __tablename__ = "school_login_records"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    logged_in_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (db.Index("ix_school_login_user_time", "user_id", "logged_in_at"),)


class LoginThrottle(db.Model):
    __tablename__ = "school_login_throttle"
    key = db.Column(db.String(64), primary_key=True)
    window_started_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    attempts = db.Column(db.Integer, nullable=False, default=0)


class LearningRecord(db.Model):
    __tablename__ = "school_learning_records"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    domain = db.Column(db.String(10), nullable=False)
    content_key = db.Column(db.String(64), nullable=False)
    stage = db.Column(db.String(200), nullable=False)
    item_number = db.Column(db.Integer, nullable=False)
    action = db.Column(db.String(20), nullable=False)
    score = db.Column(db.Integer, nullable=True)
    completed = db.Column(db.Boolean, nullable=False, default=False)
    recorded_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (
        db.Index("ix_school_learning_user_time", "user_id", "recorded_at", "id"),
    )


class LearningScope(db.Model):
    __tablename__ = "school_learning_scopes"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    catalog_json = db.Column(
        db.Text()
        .with_variant(MEDIUMTEXT(), "mysql")
        .with_variant(MEDIUMTEXT(), "mariadb"),
        nullable=False,
    )
    version = db.Column(db.String(64), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class LearningCompletion(db.Model):
    __tablename__ = "school_learning_completions"
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    domain = db.Column(db.String(10), nullable=False)
    content_key = db.Column(db.String(64), nullable=False)
    source = db.Column(db.String(16), nullable=False)
    observed_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    __table_args__ = (
        db.UniqueConstraint(
            "user_id", "domain", "content_key", name="uq_school_completion"
        ),
    )


class StudentAcademicYear(db.Model):
    """Promotion baseline, separate from existing users and learning history."""

    __tablename__ = "school_student_academic_years"
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), primary_key=True)
    academic_year = db.Column(db.Integer, nullable=False)
    updated_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


class SchoolAudit(db.Model):
    __tablename__ = "school_audit"
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    target_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    organization_id = db.Column(
        db.Integer, db.ForeignKey("school_organizations.id"), nullable=True
    )
    action = db.Column(db.String(40), nullable=False)
    recorded_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)


SCHOOL_MODELS = (
    Organization,
    Membership,
    TeacherApplication,
    AccountSecurity,
    LoginRecord,
    LoginThrottle,
    LearningRecord,
    LearningScope,
    LearningCompletion,
    StudentAcademicYear,
    SchoolAudit,
)

for model in SCHOOL_MODELS:
    model.__table__.dialect_kwargs["mysql_engine"] = "InnoDB"
