"""What the VOCA list and word pages show for one student. Reads only."""

import re

from sqlalchemy import func

from app.extensions import db
from app.models.certification import Certification
from app.models.level import Level
from app.models.user_progress import UserProgress
from app.models.vocabulary import Vocabulary
from app.services.lessons import level_info, short_date
from app.services.village_curriculum import get_village_number


def exam_results(user_id, level_id=None):
    """Latest exam per course; 'certified' is true once any exam was passed."""
    query = Certification.query.filter_by(user_id=user_id)
    if level_id is not None:
        query = query.filter_by(level_id=level_id)
    results = {}
    for item in query.order_by(Certification.exam_date, Certification.id):
        certified = item.passed or results.get(item.level_id, {}).get("certified", False)
        results[item.level_id] = {
            "score": item.score, "passed": item.passed,
            "date": short_date(item.exam_date), "certified": certified,
        }
    return results


def _group_number(level):
    match = re.search(r"-G(\d+)", level.name)
    return int(match.group(1)) if match else 0


def _cards(levels, user_id):
    totals = dict(
        db.session.query(Vocabulary.level_id, func.count(Vocabulary.id))
        .group_by(Vocabulary.level_id).all()
    )
    studied = {
        (level_id, status): count for level_id, status, count in
        db.session.query(Vocabulary.level_id, UserProgress.status, func.count(UserProgress.id))
        .join(UserProgress, UserProgress.vocabulary_id == Vocabulary.id)
        .filter(UserProgress.user_id == user_id)
        .group_by(Vocabulary.level_id, UserProgress.status)
    }
    last = (
        db.session.query(Vocabulary.level_id)
        .join(UserProgress, UserProgress.vocabulary_id == Vocabulary.id)
        .filter(UserProgress.user_id == user_id, UserProgress.last_studied_at.is_not(None))
        .order_by(UserProgress.last_studied_at.desc(), UserProgress.id.desc()).limit(1).scalar()
    )
    results = exam_results(user_id)
    cards = []
    for level in levels:
        total, done = totals.get(level.id, 0), studied.get((level.id, 2), 0)
        result = results.get(level.id)
        if (result and result["certified"]) or (total and done >= total):
            state = "pass"
        elif result:
            state = "retry"
        elif done or studied.get((level.id, 1), 0):
            state = "now"
        else:
            state = "none"
        cards.append({
            "id": level.id, "name": level.name, "info": level_info(level), "total": total,
            "done": done, "state": state, "last": level.id == last and state != "pass",
            "result": result,
        })
    return cards


def course_list(user_id):
    """Current courses by grade, then the older courses that still have exams."""
    levels = Level.query.filter(Level.deleted_at.is_(None)).all()
    current = sorted(
        (level for level in levels if level.category == "VOCA"),
        key=lambda level: (get_village_number(level) or 999, level.id),
    )
    older = {
        name: _cards(sorted(
            (level for level in levels if level.category == name),
            key=lambda level: (level.name.split("-")[0], _group_number(level), level.id),
        ), user_id)
        for name in ("초등", "중등", "고등")
    }
    grades = {}
    for card in _cards(current, user_id):
        grades.setdefault(card["info"]["grade"], []).append(card)
    return {
        "grades": [(grade, grades[grade]) for grade in sorted(grades, key=lambda g: g or 99)],
        "older": older["초등"],
        "upper": [(name, older[name]) for name in ("중등", "고등") if older[name]],
    }


def deleted_courses():
    return (
        Level.query.filter(Level.deleted_at.is_not(None))
        .order_by(Level.deleted_at.desc()).all()
    )
