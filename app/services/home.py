"""What the student home shows: where to continue, and progress per subject.

Reads the existing progress tables only; nothing here writes or changes a score.
"""

from flask import url_for

from app.extensions import db
from app.models.certification import Certification
from app.models.chapter import Chapter
from app.models.level import Level
from app.models.story import Story
from app.models.story_certification import StoryCertification
from app.models.story_progress import StoryProgress
from app.models.user_progress import UserProgress
from app.models.village_progress import VillageProgress
from app.models.vocabulary import Vocabulary
from app.services.grade_curriculum import UNIT_PLACEMENT
from app.services.lessons import lesson_info, level_info
from app.services.village_content import get_village
from app.services.village_curriculum import get_village_number

DONE_STATES = ("certified", "complete", "viewed")


def _next_unfinished(ids, finished, last):
    """The last item if it is unfinished, else the next gap, then from the start.

    Opening a Story sentence already counts as studying it, so an unfinished
    last item must be offered again rather than skipped.
    """
    start = ids.index(last) if last in ids else 0
    return next((i for i in ids[start:] + ids[:start] if i not in finished), None)


def _action(last, finished):
    return "이어서 학습하기" if last or finished else "첫 학습 시작하기"


def _voca_after(level, user_id):
    """The next course of the same grade that is not certified yet."""
    number = get_village_number(level) if level.category == "VOCA" else None
    if number not in UNIT_PLACEMENT:
        return None
    passed = {
        key for (key,) in db.session.query(Certification.level_id)
        .filter_by(user_id=user_id, passed=True)
    }
    later = {
        get_village_number(item): item
        for item in Level.query.filter_by(category="VOCA").filter(Level.deleted_at.is_(None))
        if item.id not in passed and item.vocabularies
    }
    return next((
        later[key] for key in sorted(UNIT_PLACEMENT)
        if key > number and key in later
        and UNIT_PLACEMENT[key][0] == UNIT_PLACEMENT[number][0]
    ), None)


def _story_after(chapter, user_id):
    passed = db.session.query(StoryCertification.chapter_id).filter_by(
        user_id=user_id, passed=True
    )
    place = (chapter.semester, chapter.order)
    return next((
        item for item in Chapter.query.filter_by(grade=chapter.grade)
        .filter(Chapter.id.not_in(passed)).order_by(Chapter.semester, Chapter.order)
        if (item.semester, item.order) > place and item.stories
    ), None)


def _voca_card(level, last=None, user_id=None):
    ids = [
        key for (key,) in db.session.query(Vocabulary.id)
        .filter_by(level_id=level.id).order_by(Vocabulary.id)
    ]
    if not ids:
        return None
    finished = {
        key for (key,) in db.session.query(UserProgress.vocabulary_id).filter(
            UserProgress.user_id == user_id,
            UserProgress.status == 2,
            UserProgress.vocabulary_id.in_(ids),
        )
    }
    info = level_info(level)
    card = {
        "title": f"VOCA {info['name']}", "english": info["english"], "picture": info["picture"],
        "tone": "green", "done": len(finished), "total": len(ids), "unit": "단어",
    }
    word = _next_unfinished(ids, finished, last)
    if word is not None:
        card.update(
            url=url_for("voca.level_practice", level_id=level.id, vocabulary_id=word),
            action=_action(last, finished),
        )
    elif Certification.query.filter_by(
        user_id=user_id, level_id=level.id, passed=True
    ).first():
        following = _voca_after(level, user_id)
        if following:
            return _voca_card(following, user_id=user_id)
        card.update(url=url_for("voca.index"), action="다른 과 고르기")
    else:
        card.update(
            url=url_for("exam.voca_start_exam", level_id=level.id), action="인증 시험 보기"
        )
    return card


def _story_card(chapter, last=None, user_id=None):
    stories = Story.query.filter_by(chapter_id=chapter.id).order_by(Story.order, Story.id).all()
    if not stories:
        return None
    ids = [story.id for story in stories]
    finished = {
        key for (key,) in db.session.query(StoryProgress.story_id).filter(
            StoryProgress.user_id == user_id,
            StoryProgress.status == 2,
            StoryProgress.story_id.in_(ids),
        )
    }
    card = {
        "title": f"Story {chapter.grade}학년 {chapter.order}번째 이야기",
        "english": chapter.title, "picture": "church", "tone": "yellow",
        "done": len(finished), "total": len(ids), "unit": "문장",
    }
    sentence = _next_unfinished(ids, finished, last)
    if sentence is not None:
        card.update(
            url=url_for("story.chapter_practice", chapter_id=chapter.id, story_index=ids.index(sentence) + 1),
            action=_action(last, finished),
        )
    elif StoryCertification.query.filter_by(
        user_id=user_id, chapter_id=chapter.id, passed=True
    ).first():
        following = _story_after(chapter, user_id)
        if following:
            return _story_card(following, user_id=user_id)
        card.update(url=url_for("story.index"), action="다른 이야기 고르기")
    else:
        card.update(
            url=url_for("story.story_start_exam", chapter_id=chapter.id),
            action="인증 시험 보기",
        )
    return card


def _village_card(position):
    village = get_village(position.village_number)
    info = lesson_info(position.village_number)
    if not info:
        return None
    total = village["lesson_count"]
    lesson = min(max(position.lesson_number, 1), total)
    return {
        # Village stores the last talk opened, not how many were completed.
        "title": f"Village {info['name']}", "english": info["english"],
        "picture": info["picture"], "tone": "sky",
        "done": lesson, "total": total, "unit": "대화",
        "url": url_for("village.talk", village_number=position.village_number,
                       lesson_number=lesson),
        "action": "이어서 학습하기",
    }


def _latest(query, model):
    return query.filter(model.last_studied_at.is_not(None)).order_by(
        model.last_studied_at.desc(), model.id.desc()
    ).first()


def continue_learning(user):
    """The most recently studied lesson across the three subjects, or None."""
    word = _latest(
        db.session.query(UserProgress, Level)
        .join(Vocabulary, Vocabulary.id == UserProgress.vocabulary_id)
        .join(Level, Level.id == Vocabulary.level_id)
        .filter(UserProgress.user_id == user.id, Level.deleted_at.is_(None)),
        UserProgress,
    )
    sentence = _latest(
        db.session.query(StoryProgress, Chapter)
        .join(Story, Story.id == StoryProgress.story_id)
        .join(Chapter, Chapter.id == Story.chapter_id)
        .filter(StoryProgress.user_id == user.id),
        StoryProgress,
    )
    talk = _latest(VillageProgress.query.filter_by(user_id=user.id), VillageProgress)
    found = []
    if word:
        found.append((word[0].last_studied_at, lambda: _voca_card(
            word[1], word[0].vocabulary_id, user.id)))
    if sentence:
        found.append((sentence[0].last_studied_at, lambda: _story_card(
            sentence[1], sentence[0].story_id, user.id)))
    if talk:
        found.append((talk.last_studied_at, lambda: _village_card(talk)))
    for _, build in sorted(found, key=lambda item: item[0], reverse=True):
        card = build()
        if card:
            return card
    return None


def first_lesson(user, grade):
    """Where a student with no records starts: the first course of the grade."""
    levels = {
        get_village_number(level): level
        for level in Level.query.filter_by(category="VOCA").filter(Level.deleted_at.is_(None))
    }
    for number, (unit_grade, _) in sorted(UNIT_PLACEMENT.items()):
        if unit_grade == grade and number in levels:
            card = _voca_card(levels[number], user_id=user.id)
            if card:
                return card
    chapter = Chapter.query.filter_by(grade=grade).order_by(
        Chapter.semester, Chapter.order
    ).first()
    return _story_card(chapter, user_id=user.id) if chapter else None


def subject_progress(activity):
    """Certified courses per subject, counted from the same boxes as 내 정보."""
    result = {}
    for area in activity["learning_map"]["areas"] if activity else ():
        result[area["domain"]] = {
            "done": sum(stage["state"] in DONE_STATES for stage in area["stages"]),
            "total": area["expected_stages"],
        }
    return result
