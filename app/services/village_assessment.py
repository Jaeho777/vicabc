"""Course assessment: all real lesson responses, scored and committed on server."""

from datetime import datetime, timedelta
from difflib import SequenceMatcher
import json
import re

from sqlalchemy import update

from app.extensions import db
from app.models.village_course_attempt import VillageCourseAttempt
from app.services.grade_curriculum import UNIT_PLACEMENT
from app.services.village_content import get_village

PASS_SCORE = 75  # Preserve the existing Village assessment pass threshold.
MAX_AUDIO_BYTES = 8 * 1024 * 1024
ATTEMPT_LIFETIME = timedelta(hours=24)


class AssessmentConflict(ValueError):
    """Stale, duplicate or expired answer; no result was changed."""


def course_label(number):
    grade, _ = UNIT_PLACEMENT[number]
    return f"{grade}학년 {(number - 1) % 4 + 1}과 · Village {number}"


def pending_attempt(user_id, number):
    """The unfinished attempt that can still be continued, if any."""
    return VillageCourseAttempt.query.filter(
        VillageCourseAttempt.user_id == user_id,
        VillageCourseAttempt.village_number == number,
        VillageCourseAttempt.completed.is_(False),
        VillageCourseAttempt.started_at > datetime.utcnow() - ATTEMPT_LIFETIME,
    ).order_by(VillageCourseAttempt.id.desc()).first()


def start_attempt(user_id, number):
    village = get_village(number)
    if not village:
        raise ValueError("존재하지 않는 Village입니다.")
    existing = pending_attempt(user_id, number)
    if existing:
        return existing
    # Freeze every lesson's actual question/answer, so a later content edit
    # cannot change the marking scheme halfway through an attempt.
    prompts = [
        {
            "lesson": lesson["number"],
            "prompt": lesson["dialogue_lines"][0]["text"],
            "answer": lesson["dialogue_lines"][1]["text"],
        }
        for lesson in village["lessons"]
    ]
    if not prompts or any(not p["prompt"] or not p["answer"] for p in prompts):
        raise ValueError("시험 문장이 준비되지 않았습니다.")
    attempt = VillageCourseAttempt(
        user_id=user_id, village_number=number,
        prompts_json=json.dumps(prompts, ensure_ascii=False), results_json="[]",
    )
    db.session.add(attempt)
    db.session.flush()
    return attempt


def state(attempt):
    prompts = json.loads(attempt.prompts_json)
    results = json.loads(attempt.results_json)
    expired = datetime.utcnow() - attempt.started_at >= ATTEMPT_LIFETIME
    return {
        "attempt_id": attempt.id,
        "course_label": course_label(attempt.village_number),
        "village_number": attempt.village_number,
        "revision": attempt.revision,
        "question_count": len(prompts),
        "prompt": None if attempt.completed or expired else prompts[attempt.revision]["prompt"],
        "completed": attempt.completed,
        "expired": expired and not attempt.completed,
        "passed": attempt.passed,
        "score": attempt.score,
        "pass_score": PASS_SCORE,
        "results": results,
    }


def sentence_score(response, expected):
    """Bounded word-sequence agreement, not a claim of phonetic proficiency."""
    def words(text):
        return re.findall(r"[a-z0-9]+(?:'[a-z0-9]+)?", text.lower().replace("’", "'"))

    target, actual = words(expected), words(response)
    if not actual or not target:
        return 0.0
    return round(100 * SequenceMatcher(None, target, actual, autojunk=False).ratio(), 1)


def save_answer(attempt, expected_revision, transcript):
    if attempt.completed or expected_revision != attempt.revision:
        raise AssessmentConflict("이미 처리된 답변입니다. 화면을 새로고침해 주세요.")
    if datetime.utcnow() - attempt.started_at >= ATTEMPT_LIFETIME:
        raise AssessmentConflict("시험 시간이 만료되었습니다. 다시 시작해 주세요.")
    prompts = json.loads(attempt.prompts_json)
    results = json.loads(attempt.results_json)
    prompt = prompts[expected_revision]
    # ASR output is untrusted text; bound storage and render only as text.
    transcript = (transcript or "").strip()[:500]
    results.append({
        "lesson": prompt["lesson"], "prompt": prompt["prompt"],
        "response": transcript, "expected": prompt["answer"],
        "score": sentence_score(transcript, prompt["answer"]),
    })
    completed = len(results) == len(prompts)
    score = round(sum(r["score"] for r in results) / len(results), 1) if completed else None
    changed = db.session.execute(
        update(VillageCourseAttempt).where(
            VillageCourseAttempt.id == attempt.id,
            VillageCourseAttempt.user_id == attempt.user_id,
            VillageCourseAttempt.revision == expected_revision,
            VillageCourseAttempt.completed.is_(False),
        ).values(
            results_json=json.dumps(results, ensure_ascii=False),
            revision=expected_revision + 1,
            completed=completed, score=score,
            passed=completed and score >= PASS_SCORE,
            completed_at=datetime.utcnow() if completed else None,
        ).execution_options(synchronize_session=False)
    )
    if not changed.rowcount:
        raise AssessmentConflict("다른 요청에서 처리한 답변입니다. 화면을 새로고침해 주세요.")
    from app.services.school_activity import record_learning

    record_learning(
        attempt.user_id, "village", f"{attempt.village_number}:{prompt['lesson']}",
        f"Village {attempt.village_number}", prompt["lesson"],
        score=round(results[-1]["score"]), action="assessed",
    )
    db.session.flush()
    db.session.expire(attempt)
    return state(attempt)
