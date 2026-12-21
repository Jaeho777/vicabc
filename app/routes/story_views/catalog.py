"""Bible chapter selection and page context for the authenticated learner."""

from flask import url_for
from flask_login import current_user

from app.extensions import db
from app.models.chapter import Chapter
from app.models.story import Story
from app.models.story_certification import StoryCertification
from app.models.story_progress import StoryProgress
from app.services.bible_images import chapter_cover

ELEMENTARY_CATEGORY = "초등"
ELEMENTARY_GRADES = list(range(1, 7))
STORY_SEMESTERS = (1, 2)
CHAPTERS_PER_SEMESTER = 2
VISIBLE_CHAPTER_COUNTS = {
    1: 10,
    2: 12,
    3: 12,
    4: 12,
    5: 12,
    6: 13,
}


def chapter_image_path(grade, chapter_order):
    """Chapter cards use the first illustration from the supplied PPTX."""
    return chapter_cover(grade, chapter_order)


def chapter_image_paths(chapters):
    return {
        chapter.id: chapter_image_path(chapter.grade, chapter.order)
        for chapter in chapters
    }


def get_grade_chapters(grade):
    return (
        Chapter.query.filter_by(grade=grade, category=ELEMENTARY_CATEGORY)
        .order_by(Chapter.order)
        .all()
    )


def chapter_semester_from_order(chapter_order):
    if not chapter_order or chapter_order < 1:
        return None

    return ((chapter_order - 1) // CHAPTERS_PER_SEMESTER) + 1


def get_semester_chapters(grade, semester):
    if semester not in STORY_SEMESTERS:
        return []

    chapters = get_grade_chapters(grade)
    explicit_semester_chapters = [
        chapter for chapter in chapters if chapter.semester == semester
    ]

    if explicit_semester_chapters:
        if len(explicit_semester_chapters) <= CHAPTERS_PER_SEMESTER:
            return explicit_semester_chapters

        order_matched_chapters = [
            chapter
            for chapter in explicit_semester_chapters
            if chapter_semester_from_order(chapter.order) == semester
        ]
        if order_matched_chapters:
            return order_matched_chapters[:CHAPTERS_PER_SEMESTER]

        return explicit_semester_chapters[:CHAPTERS_PER_SEMESTER]

    start_order = ((semester - 1) * CHAPTERS_PER_SEMESTER) + 1
    end_order = start_order + CHAPTERS_PER_SEMESTER
    return [
        chapter for chapter in chapters if start_order <= chapter.order < end_order
    ][:CHAPTERS_PER_SEMESTER]


def get_visible_grade_chapters(grade):
    visible_chapter_count = VISIBLE_CHAPTER_COUNTS.get(grade)
    if visible_chapter_count:
        return get_grade_chapters(grade)[:visible_chapter_count]

    visible_chapters = []
    seen_chapter_ids = set()

    for semester in STORY_SEMESTERS:
        for chapter in get_semester_chapters(grade, semester):
            if chapter.id in seen_chapter_ids:
                continue
            visible_chapters.append(chapter)
            seen_chapter_ids.add(chapter.id)

    return sorted(visible_chapters, key=lambda chapter: chapter.order)


def get_elementary_grade_counts():
    return {
        grade: len(get_visible_grade_chapters(grade)) for grade in ELEMENTARY_GRADES
    }


def get_elementary_grade_chapters():
    return {grade: get_visible_grade_chapters(grade) for grade in ELEMENTARY_GRADES}


def build_chapter_progress(chapters):
    chapter_progress = {}

    for chapter in chapters:
        total_stories = len(chapter.stories)

        if total_stories > 0:
            completed_stories = 0
            in_progress_stories = 0

            for story in chapter.stories:
                progress = StoryProgress.query.filter_by(
                    user_id=current_user.id, story_id=story.id
                ).first()

                if progress:
                    if progress.status == 2:
                        completed_stories += 1
                    elif progress.status == 1:
                        in_progress_stories += 1

            progress_percent = (completed_stories / total_stories) * 100
        else:
            completed_stories = 0
            in_progress_stories = 0
            progress_percent = 0

        chapter_progress[chapter.id] = {
            "total_stories": total_stories,
            "completed_stories": completed_stories,
            "in_progress_stories": in_progress_stories,
            "progress_percent": round(progress_percent, 1),
        }

    return chapter_progress


def build_previous_exam_results(chapters):
    previous_results = {}

    for chapter in chapters:
        latest_cert = (
            StoryCertification.query.filter(
                StoryCertification.user_id == current_user.id,
                StoryCertification.chapter_id == chapter.id,
            )
            .order_by(StoryCertification.exam_date.desc())
            .first()
        )

        if latest_cert:
            previous_results[chapter.id] = {
                "passed": latest_cert.passed,
                "score": latest_cert.score,
                "exam_date": latest_cert.exam_date,
            }

    return previous_results


def get_latest_story_learning():
    progress = (
        StoryProgress.query.filter_by(user_id=current_user.id)
        .order_by(StoryProgress.last_studied_at.desc())
        .first()
    )
    if not progress:
        return None

    story = db.session.get(Story, progress.story_id)
    if not story:
        return None

    chapter = db.session.get(Chapter, story.chapter_id)
    if not chapter:
        return None

    return {
        "progress": progress,
        "story": story,
        "chapter": chapter,
        "url": url_for(
            "story.chapter_practice", chapter_id=chapter.id, story_index=story.order
        ),
    }
