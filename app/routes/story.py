"""Stable Bible blueprint entrypoint; feature handlers live in story_views."""

from flask import Blueprint

from .story_views.exams import (
    evaluate_exam_writing,
    exam_grade_chapters,
    exam_semester_chapters,
    save_story_exam_result,
    story_exam_index,
    story_exam_result,
    story_start_exam,
    story_take_exam,
)
from .story_views.learning import (
    api_chapters,
    chapter_practice,
    chapter_stories,
    go_to_chapter,
    grade_chapters,
    index,
    play_story,
    process_audio,
    read_story,
    save_progress,
    semester_chapters,
)

story_bp = Blueprint("story", __name__, url_prefix="/story")
for rule, view, methods in (
    ("/", index, ["GET"]),
    ("/go", go_to_chapter, ["GET"]),
    ("/grade/<int:grade>", grade_chapters, ["GET"]),
    ("/grade/<int:grade>/semester/<int:semester>", semester_chapters, ["GET"]),
    ("/chapter/<int:chapter_id>", chapter_stories, ["GET"]),
    ("/chapter/<int:chapter_id>/practice/<int:story_index>", chapter_practice, ["GET"]),
    ("/chapter/<int:chapter_id>/practice", chapter_practice, ["GET"]),
    ("/chapter/<int:chapter_id>/read", read_story, ["GET"]),
    ("/chapter/<int:chapter_id>/play", play_story, ["GET"]),
    ("/process_audio", process_audio, ["POST"]),
    ("/exam/evaluate_writing", evaluate_exam_writing, ["POST"]),
    ("/save_progress", save_progress, ["POST"]),
    ("/exam", story_exam_index, ["GET"]),
    ("/exam/grade/<int:grade>", exam_grade_chapters, ["GET"]),
    (
        "/exam/grade/<int:grade>/semester/<int:semester>",
        exam_semester_chapters,
        ["GET"],
    ),
    ("/exam/chapter/<int:chapter_id>/start", story_start_exam, ["GET"]),
    ("/exam/chapter/<int:chapter_id>/exam/<int:story_index>", story_take_exam, ["GET"]),
    ("/save_story_exam_result", save_story_exam_result, ["POST"]),
    ("/exam/chapter/<int:chapter_id>/result", story_exam_result, ["GET"]),
    ("/api/chapters/<int:grade>/<int:semester>", api_chapters, ["GET"]),
    ("/api/chapters/<int:grade>", api_chapters, ["GET"]),
):
    story_bp.add_url_rule(rule, view_func=view, methods=methods)
