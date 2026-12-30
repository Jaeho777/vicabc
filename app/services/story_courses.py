"""What the Bible Story lists and lesson pages show for one student. Reads only."""

from sqlalchemy import func

from app.extensions import db
from app.models.story import Story
from app.models.story_certification import StoryCertification
from app.models.story_progress import StoryProgress
from app.services.bible_images import chapter_cover, grade_cover
from app.services.lessons import short_date
from app.services.story_lessons import lesson_content


def chapter_info(chapter):
    """Names, the Korean title and the cover; the cover is the first picture of the supplied PPTX."""
    return {
        "name": f"{chapter.grade}학년 {chapter.order}번째 이야기",
        "title": chapter.title,
        "korean": (lesson_content(chapter) or {}).get("korean", ""),
        "cover": chapter_cover(chapter.grade, chapter.order),
    }


def exam_results(user_id, chapter_id=None):
    """Latest exam per chapter; 'certified' is true once any exam was passed."""
    query = StoryCertification.query.filter(
        StoryCertification.user_id == user_id, StoryCertification.chapter_id.is_not(None)
    )
    if chapter_id is not None:
        query = query.filter_by(chapter_id=chapter_id)
    results = {}
    for item in query.order_by(StoryCertification.exam_date, StoryCertification.id):
        certified = item.passed or results.get(item.chapter_id, {}).get("certified", False)
        results[item.chapter_id] = {
            "score": item.score, "passed": item.passed,
            "date": short_date(item.exam_date), "certified": certified,
        }
    return results


def chapter_cards(chapters, user_id):
    """One card per chapter: cover, certified sentences, latest exam and state."""
    ids = [chapter.id for chapter in chapters]
    if not ids:
        return []
    totals = dict(
        db.session.query(Story.chapter_id, func.count(Story.id))
        .filter(Story.chapter_id.in_(ids)).group_by(Story.chapter_id).all()
    )
    studied = {
        (chapter_id, status): count for chapter_id, status, count in
        db.session.query(Story.chapter_id, StoryProgress.status, func.count(StoryProgress.id))
        .join(StoryProgress, StoryProgress.story_id == Story.id)
        .filter(StoryProgress.user_id == user_id, Story.chapter_id.in_(ids))
        .group_by(Story.chapter_id, StoryProgress.status)
    }
    last = (
        db.session.query(Story.chapter_id)
        .join(StoryProgress, StoryProgress.story_id == Story.id)
        .filter(StoryProgress.user_id == user_id, StoryProgress.last_studied_at.is_not(None))
        .order_by(StoryProgress.last_studied_at.desc(), StoryProgress.id.desc())
        .limit(1).scalar()
    )
    results = exam_results(user_id)
    cards = []
    for chapter in chapters:
        total, done = totals.get(chapter.id, 0), studied.get((chapter.id, 2), 0)
        result = results.get(chapter.id)
        if (result and result["certified"]) or (total and done >= total):
            state = "pass"
        elif result:
            state = "retry"
        elif done or studied.get((chapter.id, 1), 0):
            state = "now"
        else:
            state = "none"
        cards.append({
            "id": chapter.id, "order": chapter.order, **chapter_info(chapter),
            "total": total, "done": done, "state": state, "result": result,
            "last": chapter.id == last and state != "pass",
        })
    return cards


def grade_cards(chapters_by_grade, user_id):
    """One card per grade: certified once every story is, studying once any was opened."""
    every = [chapter for chapters in chapters_by_grade.values() for chapter in chapters]
    states = {card["id"]: card["state"] for card in chapter_cards(every, user_id)}
    cards = []
    for grade, chapters in chapters_by_grade.items():
        found = {states[chapter.id] for chapter in chapters}
        state = "none" if found <= {"none"} else "pass" if found == {"pass"} else "now"
        cards.append({
            "number": grade, "count": len(chapters), "cover": grade_cover(grade), "state": state,
        })
    return cards
