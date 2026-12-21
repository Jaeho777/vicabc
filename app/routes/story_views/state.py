"""Legacy Bible exam session state, input normalization and learning updates.

This preserves existing evaluation policy; it is not a certified pronunciation test.
"""

from datetime import datetime
from difflib import SequenceMatcher

from flask import request, session
from flask_login import current_user

from app.extensions import db
from app.models.story import Story
from app.models.story_progress import StoryProgress


def normalize_score(value):
    try:
        score = int(round(float(value)))
    except (TypeError, ValueError):
        return 0
    return max(0, min(score, 100))


def parse_positive_int(value):
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        return None
    return parsed if parsed > 0 else None


def get_json_payload():
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def normalize_text_for_similarity(text):
    return " ".join((text or "").strip().lower().split())


def calculate_text_similarity_score(submitted_text, reference_text):
    submitted = normalize_text_for_similarity(submitted_text)
    reference = normalize_text_for_similarity(reference_text)

    if not submitted or not reference:
        return 0

    return normalize_score(SequenceMatcher(None, submitted, reference).ratio() * 100)


def story_exam_session_key(chapter_id):
    return f"story_exam_chapter_{chapter_id}"


def story_exam_results_key(chapter_id):
    return f"story_exam_results_{chapter_id}"


def story_exam_speaking_key(chapter_id):
    return f"story_exam_speaking_scores_{chapter_id}"


def get_story_exam_story_ids(chapter_id):
    return session.get(story_exam_session_key(chapter_id), [])


def get_story_exam_story(chapter_id, story_id):
    if not chapter_id or not story_id:
        return None

    story_ids = get_story_exam_story_ids(chapter_id)
    if story_id not in story_ids:
        return None

    return Story.query.filter_by(id=story_id, chapter_id=chapter_id).first()


def store_story_exam_speaking_score(chapter_id, story_id, score):
    scores = session.get(story_exam_speaking_key(chapter_id), {})
    current_score = normalize_score(scores.get(str(story_id), 0))
    scores[str(story_id)] = max(current_score, normalize_score(score))
    session[story_exam_speaking_key(chapter_id)] = scores
    session.modified = True


def touch_story_progress(story_id):
    progress = StoryProgress.query.filter_by(
        user_id=current_user.id,
        story_id=story_id,
    ).first()

    if progress:
        progress.last_studied_at = datetime.utcnow()
        db.session.commit()
        return progress

    progress = StoryProgress(
        user_id=current_user.id,
        story_id=story_id,
        status=1,
        last_studied_at=datetime.utcnow(),
    )
    db.session.add(progress)
    db.session.commit()
    return progress
