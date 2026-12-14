"""Immutable activity history and explicit, fixed learning denominators."""

import hashlib
import json
import math
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

from flask import current_app
from sqlalchemy import func

from app.extensions import db
from app.models.chapter import Chapter
from app.models.level import Level
from app.models.school import (
    LearningCompletion,
    LearningRecord,
    LearningScope,
    LoginRecord,
)
from app.models.story import Story
from app.models.story_progress import StoryProgress
from app.models.user_progress import UserProgress
from app.models.vocabulary import Vocabulary
from app.models.village_progress import VillageProgress
from app.services.grade_curriculum import (
    GRADES,
    default_grade,
    entries_for_grade,
    grade_learning_map,
)


KOREA = ZoneInfo("Asia/Seoul")
DOMAIN_NAMES = {"voca": "단어", "story": "스토리", "village": "회화"}


def korean_time(value):
    if value is None:
        return "기록 없음"
    return (
        value.replace(tzinfo=timezone.utc).astimezone(KOREA).strftime("%Y-%m-%d %H:%M")
    )


def selected_grade():
    """Read-only UI selection; never changes the student's registered grade."""
    from flask import abort, request

    value = request.args.get("grade")
    if value is None:
        return None
    if value not in tuple(map(str, GRADES)):
        abort(400, "학년은 1~6학년을 선택해주세요.")
    return int(value)


def selected_village_grade():
    """Village-only lookup; never update a user's actual grade or curriculum."""
    from flask import abort, request

    value = request.args.get("village_grade")
    if value is None:
        return None
    if value not in ("1", "2", "3", "4"):
        abort(400, "Village 학년은 1~4학년을 선택해주세요.")
    return int(value)


def _resolved_scope_entries(scopes):
    """Enrich immutable legacy scopes in two batches; keep original saved fields."""
    words = {
        int(e["key"])
        for items in scopes.values()
        for e in items
        if e["domain"] == "voca" and "stage_key" not in e and str(e["key"]).isdigit()
    }
    stories = {
        int(e["key"])
        for items in scopes.values()
        for e in items
        if e["domain"] == "story"
        and ("grade" not in e or "stage_key" not in e)
        and str(e["key"]).isdigit()
    }
    metadata = {}
    if words:
        for word_id, level_id in (
            db.session.query(Vocabulary.id, Vocabulary.level_id)
            .filter(Vocabulary.id.in_(words))
            .all()
        ):
            metadata[("voca", str(word_id))] = {"stage_key": f"level:{level_id}"}
    if stories:
        for story_id, chapter in (
            db.session.query(Story.id, Chapter)
            .join(Chapter)
            .filter(Story.id.in_(stories))
            .all()
        ):
            metadata[("story", str(story_id))] = {
                "stage_key": f"chapter:{chapter.id}",
                "grade": chapter.grade,
                "semester": chapter.semester,
                "curriculum_number": chapter.order,
            }
    return {
        uid: [{**metadata.get((e["domain"], str(e["key"])), {}), **e} for e in items]
        for uid, items in scopes.items()
    }


def _course_certifications(user_ids):
    from app.models.certification import Certification
    from app.models.story_certification import StoryCertification
    from app.models.village_certification import VillageCertification
    from app.models.village_course_attempt import VillageCourseAttempt

    result = {uid: set() for uid in user_ids}
    for model, column, domain, prefix in (
        (Certification, Certification.level_id, "voca", "level"),
        (StoryCertification, StoryCertification.chapter_id, "story", "chapter"),
    ):
        for uid, content_id in (
            db.session.query(model.user_id, column)
            .filter(
                model.user_id.in_(user_ids), model.passed.is_(True), column.is_not(None)
            )
            .distinct()
            .all()
        ):
            result[uid].add((domain, f"{prefix}:{content_id}"))
    for uid, number in db.session.query(
        VillageCourseAttempt.user_id, VillageCourseAttempt.village_number
    ).filter(
        VillageCourseAttempt.user_id.in_(user_ids),
        VillageCourseAttempt.completed.is_(True),
        VillageCourseAttempt.passed.is_(True),
    ).distinct().all():
        result[uid].add(("village", f"village:{number}"))
    village_passed = {
        uid
        for (uid,) in db.session.query(VillageCertification.user_id)
        .filter(
            VillageCertification.user_id.in_(user_ids),
            VillageCertification.passed.is_(True),
        )
        .distinct()
        .all()
    }
    return result, village_passed


def roster_learning_briefs(users):
    """Batch grade summaries for authorized rows only; no per-student queries."""
    user_ids = [user.id for user in users]
    if not user_ids:
        return {}
    scopes = LearningScope.query.filter(LearningScope.user_id.in_(user_ids)).all()
    entries = _resolved_scope_entries(
        {scope.user_id: json.loads(scope.catalog_json) for scope in scopes}
    )
    studied = {user_id: set() for user_id in user_ids}
    completions = {user_id: set() for user_id in user_ids}
    allowed_keys = {
        user.id: {
            (e["domain"], str(e["key"]))
            for e in entries_for_grade(entries.get(user.id, []), default_grade(user))
        }
        for user in users
    }
    positions = {user_id: {} for user_id in user_ids}

    def remember_position(user_id, domain, key, recorded_at):
        key = str(key)
        if recorded_at is None or (domain, key) not in allowed_keys[user_id]:
            return
        previous = positions[user_id].get(domain)
        if previous is None or recorded_at > previous["recorded_at"]:
            positions[user_id][domain] = {"key": key, "recorded_at": recorded_at}

    for user_id, domain, key, completed, recorded_at in (
        db.session.query(
            LearningRecord.user_id,
            LearningRecord.domain,
            LearningRecord.content_key,
            LearningRecord.completed,
            func.max(LearningRecord.recorded_at),
        )
        .filter(LearningRecord.user_id.in_(user_ids))
        .group_by(
            LearningRecord.user_id,
            LearningRecord.domain,
            LearningRecord.content_key,
            LearningRecord.completed,
        )
        .all()
    ):
        studied[user_id].add((domain, key))
        if completed:
            completions[user_id].add((domain, key))
        remember_position(user_id, domain, key, recorded_at)
    for user_id, domain, key in (
        db.session.query(
            LearningCompletion.user_id,
            LearningCompletion.domain,
            LearningCompletion.content_key,
        )
        .filter(LearningCompletion.user_id.in_(user_ids))
        .all()
    ):
        studied[user_id].add((domain, key))
        completions[user_id].add((domain, key))
    for domain, model, key in (
        ("voca", UserProgress, UserProgress.vocabulary_id),
        ("story", StoryProgress, StoryProgress.story_id),
    ):
        for user_id, content_key, status, recorded_at in (
            db.session.query(model.user_id, key, model.status, model.last_studied_at)
            .filter(
                model.user_id.in_(user_ids),
                db.or_(model.study_count > 0, model.total_score > 0, model.status == 2),
            )
            .all()
        ):
            studied[user_id].add((domain, str(content_key)))
            if status == 2:
                completions[user_id].add((domain, str(content_key)))
            remember_position(user_id, domain, content_key, recorded_at)
    for item in VillageProgress.query.filter(
        VillageProgress.user_id.in_(user_ids), VillageProgress.study_count > 0
    ).all():
        studied[item.user_id].add(
            ("village", f"{item.village_number}:{item.lesson_number}")
        )
        remember_position(
            item.user_id,
            "village",
            f"{item.village_number}:{item.lesson_number}",
            item.last_studied_at,
        )
    certifications, village_passed = _course_certifications(user_ids)
    result = {}
    for user in users:
        grade = default_grade(user)
        report = grade_learning_map(
            entries.get(user.id, []),
            studied[user.id],
            completions[user.id],
            positions[user.id],
            grade,
            certifications[user.id],
        )
        if user.id in village_passed and report["areas"][1]["certification_label"] == "기록 없음":
            report["areas"][1][
                "certification_label"
            ] = "종합 인증 합격 · 과별 정보 없음"
        result[user.id] = {"grade": grade, "report": report}
    return result


def catalog():
    from app.services.village_content import get_village_catalog, get_village

    words = (
        db.session.query(Vocabulary, Level)
        .join(Level)
        .filter(Level.deleted_at.is_(None))
        .order_by(Level.id, Vocabulary.id)
        .all()
    )
    stories = (
        db.session.query(Story, Chapter)
        .join(Chapter)
        .order_by(Chapter.id, Story.order, Story.id)
        .all()
    )
    entries = []
    counters = {}
    for word, level in words:
        counters[level.id] = counters.get(level.id, 0) + 1
        entries.append(
            {
                "domain": "voca",
                "key": str(word.id),
                "stage": level.name,
                "stage_key": f"level:{level.id}",
                "number": counters[level.id],
            }
        )
    for story, chapter in stories:
        entries.append(
            {
                "domain": "story",
                "key": str(story.id),
                "stage": chapter.title,
                "stage_key": f"chapter:{chapter.id}",
                "grade": chapter.grade,
                "semester": chapter.semester,
                "curriculum_number": chapter.order,
                "number": story.order,
            }
        )
    for entry in get_village_catalog():
        village = get_village(entry["number"])
        if not village:
            continue
        for lesson in village["lessons"]:
            entries.append(
                {
                    "domain": "village",
                    "key": f"{village['number']}:{lesson['number']}",
                    "stage": f"Village {village['number']}",
                    "stage_key": f"village:{village['number']}",
                    "number": lesson["number"],
                }
            )
    return entries


def assign_scope(user, entries=None):
    existing = db.session.get(LearningScope, user.id)
    if existing:
        return existing
    serialized = json.dumps(
        catalog() if entries is None else entries, ensure_ascii=False, sort_keys=True
    )
    scope = LearningScope(
        user_id=user.id,
        catalog_json=serialized,
        version=hashlib.sha256(serialized.encode()).hexdigest(),
    )
    db.session.add(scope)
    return scope


def record_learning(
    user_id, domain, key, stage, number, score=None, completed=False, action="submitted"
):
    """Append in the SAME transaction as legacy progress; never commit here."""
    if "school" not in current_app.blueprints:
        return
    db.session.add(
        LearningRecord(
            user_id=user_id,
            domain=domain,
            content_key=str(key),
            stage=stage[:200],
            item_number=number,
            score=score,
            completed=completed,
            action=action,
        )
    )
    if completed:
        preserve_completion(user_id, domain, key)


def preserve_completion(user_id, domain, key, source="submission"):
    if not LearningCompletion.query.filter_by(
        user_id=user_id, domain=domain, content_key=str(key)
    ).first():
        db.session.add(
            LearningCompletion(
                user_id=user_id, domain=domain, content_key=str(key), source=source
            )
        )


def record_word(user_id, word, score, completed):
    from flask import session

    number = Vocabulary.query.filter(
        Vocabulary.level_id == word.level_id, Vocabulary.id <= word.id
    ).count()
    order = session.get(f"level_{word.level_id}_words", [])
    if isinstance(order, list) and word.id in order:
        number = order.index(word.id) + 1
    record_learning(user_id, "voca", word.id, word.level.name, number, score, completed)


def record_story(user_id, story, score, completed):
    record_learning(
        user_id,
        "story",
        story.id,
        story.chapter_obj.title,
        story.order,
        score,
        completed,
    )


def score_fields(data):
    if not isinstance(data, dict):
        raise ValueError("학습 결과 형식이 올바르지 않습니다.")
    values = []
    for key in ("speaking_score", "english_writing_score", "korean_writing_score"):
        value = data.get(key, 0)
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 100
        ):
            raise ValueError("점수는 0~100 사이의 숫자여야 합니다.")
        values.append(int(value))
    return values


def summary(user, days=30, now=None, grade=None, village_grade=None):
    now = now or datetime.utcnow()
    today = now.replace(tzinfo=timezone.utc).astimezone(KOREA).date()
    joined = user.registered_date.replace(tzinfo=timezone.utc).astimezone(KOREA).date()
    first_day = max(today - timedelta(days=days - 1), joined)
    collection_started = current_app.config.get("SCHOOL_ACTIVITY_STARTED_AT")
    if collection_started:
        began = datetime.fromisoformat(collection_started)
        if began.tzinfo is None:
            began = began.replace(tzinfo=timezone.utc)
        first_day = max(first_day, began.astimezone(KOREA).date())
    elapsed_days = max((today - first_day).days + 1, 1)
    start = (
        datetime.combine(first_day, time.min, KOREA)
        .astimezone(timezone.utc)
        .replace(tzinfo=None)
    )
    logins = (
        LoginRecord.query.filter(
            LoginRecord.user_id == user.id,
            LoginRecord.logged_in_at >= start,
            LoginRecord.logged_in_at <= now,
        )
        .order_by(LoginRecord.logged_in_at.desc())
        .all()
    )
    login_days = {
        item.logged_in_at.replace(tzinfo=timezone.utc).astimezone(KOREA).date()
        for item in logins
    }
    last_login = (
        LoginRecord.query.filter_by(user_id=user.id)
        .order_by(LoginRecord.logged_in_at.desc())
        .first()
    )
    scope = db.session.get(LearningScope, user.id)
    entries = _resolved_scope_entries(
        {user.id: json.loads(scope.catalog_json) if scope else []}
    )[user.id]
    records = (
        LearningRecord.query.filter_by(user_id=user.id)
        .order_by(LearningRecord.recorded_at.desc(), LearningRecord.id.desc())
        .limit(50)
        .all()
    )
    # History is authoritative from rollout onwards. Legacy rows supplement
    # current state, but do not fabricate historic logins or completion dates.
    completions = set(
        db.session.query(LearningRecord.domain, LearningRecord.content_key)
        .filter_by(user_id=user.id, completed=True)
        .distinct()
        .all()
    )
    completions.update(
        db.session.query(LearningCompletion.domain, LearningCompletion.content_key)
        .filter_by(user_id=user.id)
        .all()
    )
    completions.update(
        ("voca", str(p.vocabulary_id))
        for p in UserProgress.query.filter_by(user_id=user.id, status=2).all()
    )
    completions.update(
        ("story", str(p.story_id))
        for p in StoryProgress.query.filter_by(user_id=user.id, status=2).all()
    )
    studied = set(
        db.session.query(LearningRecord.domain, LearningRecord.content_key)
        .filter_by(user_id=user.id)
        .distinct()
        .all()
    )
    studied.update(
        ("voca", str(p.vocabulary_id))
        for p in UserProgress.query.filter(
            UserProgress.user_id == user.id,
            db.or_(
                UserProgress.study_count > 0,
                UserProgress.total_score > 0,
                UserProgress.status == 2,
            ),
        ).all()
    )
    studied.update(
        ("story", str(p.story_id))
        for p in StoryProgress.query.filter(
            StoryProgress.user_id == user.id,
            db.or_(
                StoryProgress.study_count > 0,
                StoryProgress.total_score > 0,
                StoryProgress.status == 2,
            ),
        ).all()
    )
    studied.update(completions)
    # A legacy Village row proves ONLY its saved lesson was opened, not all
    # earlier lessons. It never proves completion or an exam score.
    village_positions = VillageProgress.query.filter(
        VillageProgress.user_id == user.id, VillageProgress.study_count > 0
    ).all()
    studied.update(
        ("village", f"{p.village_number}:{p.lesson_number}") for p in village_positions
    )
    selected_grade = grade if grade is not None else default_grade(user)
    grade_keys = {
        domain: [
            str(e["key"])
            for e in entries_for_grade(
                entries,
                village_grade if domain == "village" and village_grade is not None
                else selected_grade,
            )
            if e["domain"] == domain
        ]
        for domain in DOMAIN_NAMES
    }
    positions = {}
    for domain in DOMAIN_NAMES:
        latest = (
            LearningRecord.query.filter_by(user_id=user.id, domain=domain)
            .filter(LearningRecord.content_key.in_(grade_keys[domain]))
            .order_by(LearningRecord.recorded_at.desc(), LearningRecord.id.desc())
            .first()
        )
        if latest:
            positions[domain] = {
                "key": latest.content_key,
                "recorded_at": latest.recorded_at,
            }
    # Legacy progress can supply a saved position without fabricating history.
    for domain, model, key_column in (
        ("voca", UserProgress, "vocabulary_id"),
        ("story", StoryProgress, "story_id"),
    ):
        latest = (
            model.query.filter(
                model.user_id == user.id,
                getattr(model, key_column).in_(grade_keys[domain]),
                db.or_(model.study_count > 0, model.total_score > 0, model.status == 2),
            )
            .order_by(model.last_studied_at.desc(), model.id.desc())
            .first()
        )
        if (
            latest
            and latest.last_studied_at
            and (
                domain not in positions
                or latest.last_studied_at > positions[domain]["recorded_at"]
            )
        ):
            positions[domain] = {
                "key": str(getattr(latest, key_column)),
                "recorded_at": latest.last_studied_at,
            }
    latest_village = max(
        [
            p
            for p in village_positions
            if f"{p.village_number}:{p.lesson_number}" in grade_keys["village"]
        ],
        key=lambda p: p.last_studied_at,
        default=None,
    )
    if latest_village and (
        "village" not in positions
        or latest_village.last_studied_at > positions["village"]["recorded_at"]
    ):
        positions["village"] = {
            "key": f"{latest_village.village_number}:{latest_village.lesson_number}",
            "recorded_at": latest_village.last_studied_at,
        }
    areas = []
    for domain, label in DOMAIN_NAMES.items():
        keys = {(domain, item["key"]) for item in entries if item["domain"] == domain}
        done, attempted = len(keys & completions), len(keys & studied)
        areas.append(
            {
                "domain": domain,
                "label": label,
                "total": len(keys),
                "done": done,
                "attempted": attempted,
                "rate": (
                    done / len(keys) * 100 if keys and domain != "village" else None
                ),
                "attempt_rate": attempted / len(keys) * 100 if keys else None,
            }
        )
    # A visit is not a passed conversation lesson. Do not invent a completion
    # score or silently average only the two available areas.
    overall = (
        None
        if not scope or any(a["rate"] is None for a in areas)
        else sum(a["rate"] for a in areas) / 3
    )
    if selected_grade is not None and selected_grade not in GRADES:
        raise ValueError("학년은 1~6학년을 선택해주세요.")
    certifications, village_passed = _course_certifications([user.id])
    learning_map = grade_learning_map(
        entries,
        studied,
        completions,
        positions,
        selected_grade,
        certifications[user.id],
        village_grade=village_grade,
    )
    if user.id in village_passed and learning_map["areas"][1]["certification_label"] == "기록 없음":
        learning_map["areas"][1][
            "certification_label"
        ] = "종합 인증 합격 · 과별 정보 없음"
    return {
        "days": days,
        "elapsed_days": elapsed_days,
        "login_count": len(logins),
        "login_days": len(login_days),
        "login_rate": len(login_days) / elapsed_days * 100,
        "last_login": last_login,
        "areas": areas,
        "overall": overall,
        "progress": learning_map["percent"],
        "records": records,
        "logins": logins[:20],
        "scope": scope,
        "current_position": records[0] if records else None,
        "domain_names": DOMAIN_NAMES,
        "learning_map": learning_map,
        "default_grade": default_grade(user),
    }
