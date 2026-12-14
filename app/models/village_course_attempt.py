"""Additive, course-specific assessment ledger; legacy diagnoses stay intact."""

from datetime import datetime

from app.extensions import db


class VillageCourseAttempt(db.Model):
    __tablename__ = "village_course_attempts"
    __table_args__ = (
        db.CheckConstraint("village_number BETWEEN 1 AND 16"),
        db.CheckConstraint("revision >= 0"),
        db.Index("ix_village_course_user_course", "user_id", "village_number"),
        {"mysql_engine": "InnoDB"},
    )

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    village_number = db.Column(db.Integer, nullable=False)
    prompts_json = db.Column(db.Text, nullable=False)
    results_json = db.Column(db.Text, nullable=False, default="[]")
    rubric_version = db.Column(db.String(32), nullable=False, default="sentence-match-v1")
    revision = db.Column(db.Integer, nullable=False, default=0)
    completed = db.Column(db.Boolean, nullable=False, default=False)
    passed = db.Column(db.Boolean, nullable=False, default=False)
    score = db.Column(db.Float)
    started_at = db.Column(db.DateTime, nullable=False, default=datetime.utcnow)
    completed_at = db.Column(db.DateTime)
