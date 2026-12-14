"""March 1 promotion. First observation establishes a baseline, never backdates."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models.school import StudentAcademicYear
from app.models.user import User

KOREA = ZoneInfo("Asia/Seoul")
SCHOOL_PATH = tuple(
    (school, grade)
    for school, maximum in (("초등", 6), ("중등", 3), ("고등", 3))
    for grade in range(1, maximum + 1)
) + (("졸업", 0),)


def academic_year(today=None):
    today = today or datetime.now(KOREA).date()
    return today.year - (today < date(today.year, 3, 1))


def next_grade(user, years):
    school = user.education_level or ("초등" if 1 <= user.grade <= 6 else None)
    current = (school, user.grade)
    if current not in SCHOOL_PATH:
        return None
    return SCHOOL_PATH[min(SCHOOL_PATH.index(current) + years, len(SCHOOL_PATH) - 1)]


def reset_grade_year(user, today=None):
    """Manual grade change starts this school year; callers own the transaction."""
    state = db.session.get(StudentAcademicYear, user.id)
    if state is None:
        state = StudentAcademicYear(user_id=user.id)
        db.session.add(state)
    state.academic_year = academic_year(today)
    state.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)


def synchronize_grades(users, today=None):
    """Batch baseline lookup; conditional update prevents duplicate promotions.

    Returns changed rows. Caller commits once; no cron deployment is implicit.
    """
    users = [user for user in users if next_grade(user, 0) is not None]
    if not users:
        return 0
    year = academic_year(today)
    states = {
        state.user_id: state
        for state in StudentAcademicYear.query.filter(
            StudentAcademicYear.user_id.in_([user.id for user in users])
        ).all()
    }
    changed = 0
    for user in users:
        state = states.get(user.id)
        if state is None:
            # New/legacy account: do not guess the year of an old grade.
            values = dict(
                user_id=user.id,
                academic_year=year,
                updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
            if db.engine.dialect.name == "sqlite":
                # A standalone SQLite SAVEPOINT could commit on RELEASE, even
                # when the caller later rolls back a dry run. Use one INSERT.
                from sqlalchemy.dialects.sqlite import insert

                result = db.session.execute(
                    insert(StudentAcademicYear)
                    .values(**values)
                    .on_conflict_do_nothing(index_elements=["user_id"])
                )
                changed += result.rowcount
                continue
            if db.engine.dialect.name in ("mysql", "mariadb"):
                from sqlalchemy.dialects.mysql import insert

                statement = insert(StudentAcademicYear).values(**values)
                db.session.execute(
                    statement.on_duplicate_key_update(
                        user_id=statement.inserted.user_id
                    )
                )
                changed += 1
                continue
            try:
                with db.session.begin_nested():
                    reset_grade_year(user, today)
                    db.session.flush()
                changed += 1
            except IntegrityError:
                # A parallel request already established this baseline.
                pass
            continue
        if state.academic_year >= year:
            continue
        locked = db.session.execute(
            select(User)
            .where(User.id == user.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        ).scalar_one()
        result = db.session.execute(
            update(StudentAcademicYear)
            .where(
                StudentAcademicYear.user_id == user.id,
                StudentAcademicYear.academic_year == state.academic_year,
            )
            .values(
                academic_year=year,
                updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
            .execution_options(synchronize_session=False)
        )
        if result.rowcount:
            school, grade = next_grade(locked, year - state.academic_year)
            locked.education_level, locked.grade = school, grade
            db.session.expire(state)
            changed += 1
    return changed
