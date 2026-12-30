"""Bible browsing, practice, audio recognition and learning history writes."""

import os
import tempfile
from datetime import datetime

from flask import flash, jsonify, redirect, render_template, request, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models.chapter import Chapter
from app.models.story import Story
from app.models.story_progress import StoryProgress
from app.services.bible_images import story_visuals
from app.services.story_lessons import book_pages, lesson_content, lesson_game
from app.services.story_courses import chapter_cards, chapter_info, exam_results, grade_cards

from .catalog import (
    ELEMENTARY_GRADES,
    build_chapter_progress,
    get_elementary_grade_chapters,
    get_latest_story_learning,
    get_semester_chapters,
    get_visible_grade_chapters,
)
from .state import (
    get_json_payload,
    get_story_exam_story,
    parse_positive_int,
    store_story_exam_speaking_score,
    touch_story_progress,
)


@login_required
def index():
    return render_template(
        "story/index.html",
        grades=grade_cards(get_elementary_grade_chapters(), current_user.id),
        latest_learning=get_latest_story_learning(),
    )


@login_required
def go_to_chapter():
    grade = parse_positive_int(request.args.get("grade"))
    chapter_order = parse_positive_int(request.args.get("chapter"))

    if not grade or not chapter_order:
        flash("학년과 챕터 번호를 선택해 주세요.", "warning")
        return redirect(url_for("story.index"))

    chapter = next(
        (
            item
            for item in get_visible_grade_chapters(grade)
            if item.order == chapter_order
        ),
        None,
    )

    if not chapter:
        flash(f"{grade}학년 Chapter {chapter_order}를 찾지 못했습니다.", "warning")
        return redirect(url_for("story.index"))

    return redirect(url_for("story.chapter_stories", chapter_id=chapter.id))


def _chapter_list(grade, chapters, semester=None):
    return render_template(
        "story/semester_chapters.html",
        grade=grade,
        semester=semester,
        grades=ELEMENTARY_GRADES,
        cards=chapter_cards(chapters, current_user.id),
    )


@login_required
def grade_chapters(grade):
    return _chapter_list(grade, get_visible_grade_chapters(grade))


@login_required
def semester_chapters(grade, semester):
    return _chapter_list(grade, get_semester_chapters(grade, semester), semester)


@login_required
def chapter_stories(chapter_id):
    """특정 챕터의 스토리 목록"""
    chapter = Chapter.query.get_or_404(chapter_id)
    stories = Story.query.filter_by(chapter_id=chapter_id).order_by(Story.order).all()
    progress = {
        item.story_id: item
        for item in StoryProgress.query.filter(
            StoryProgress.user_id == current_user.id,
            StoryProgress.story_id.in_([story.id for story in stories]),
        )
    }
    # 마지막에 연 문장부터 이어서 학습
    numbers = {story.id: number for number, story in enumerate(stories, start=1)}
    opened = [item for item in progress.values() if item.last_studied_at]
    latest = max(opened, key=lambda item: item.last_studied_at, default=None)

    content = lesson_content(chapter) if stories else None

    return render_template(
        "story/chapter_stories.html",
        chapter=chapter,
        content=content,
        game=lesson_game(stories, content) if content else None,
        info=chapter_info(chapter),
        stories=stories,
        progress=progress,
        completed=sum(item.status == 2 for item in progress.values()),
        resume=numbers[latest.story_id] if latest else None,
        exam_ready=bool(stories) and all(story.audio_filename for story in stories),
        exam_result=exam_results(current_user.id, chapter_id).get(chapter_id),
    )


def _book(chapter_id):
    chapter = Chapter.query.get_or_404(chapter_id)
    stories = Story.query.filter_by(chapter_id=chapter_id).order_by(Story.order).all()
    return chapter, stories, lesson_content(chapter) if stories else None


@login_required
def read_story(chapter_id):
    """그림책처럼 한 쪽씩 읽고 마지막에 성경 말씀을 본다."""
    chapter, stories, content = _book(chapter_id)
    if not content:
        return redirect(url_for("story.chapter_stories", chapter_id=chapter_id))
    return render_template(
        "story/read_story.html",
        chapter=chapter,
        content=content,
        pages=book_pages(chapter, stories, content),
    )


@login_required
def play_story(chapter_id):
    """1·2학년은 낱말 찾기, 3~6학년은 퀴즈. 연습이라 점수를 저장하지 않는다."""
    chapter, stories, content = _book(chapter_id)
    game = lesson_game(stories, content) if content else None
    if not game:
        return redirect(url_for("story.chapter_stories", chapter_id=chapter_id))
    return render_template("story/play_story.html", chapter=chapter, game=game)


@login_required
def chapter_practice(chapter_id, story_index=None):
    """챕터 내 스토리 순서대로 연습"""
    chapter = Chapter.query.get_or_404(chapter_id)
    stories = Story.query.filter_by(chapter_id=chapter_id).order_by(Story.order).all()

    if not stories:
        flash("이 챕터에 등록된 스토리가 없습니다.", "info")
        return redirect(url_for("story.chapter_stories", chapter_id=chapter_id))

    # 총 스토리 수
    total_stories = len(stories)

    # story_index가 지정되지 않았으면 첫 번째 스토리
    if story_index is None:
        story_index = 1

    # 인덱스 조정 (1부터 시작)
    array_index = story_index - 1
    if array_index < 0 or array_index >= total_stories:
        array_index = 0
        story_index = 1

    story = stories[array_index]
    existing_progress = touch_story_progress(story.id)

    return render_template(
        "story/practice_story.html",
        chapter=chapter,
        story_visuals=story_visuals(
            chapter.grade, chapter.order, story.order, story.english_text
        ),
        story=story,
        story_number=story_index,
        total_stories=total_stories,
        existing_progress=existing_progress,
    )


@login_required
def process_audio():
    if "audio" not in request.files:
        return jsonify({"error": "No audio file provided"}), 400

    audio_file = request.files["audio"]
    exam_mode = request.form.get("exam_mode") == "1"
    chapter_id = request.form.get("chapter_id", type=int)
    story_id = request.form.get("story_id", type=int)
    story = get_story_exam_story(chapter_id, story_id) if exam_mode else None
    text_to_compare = story.english_text if story else request.form.get("word", "")

    if exam_mode and not story:
        return jsonify({"error": "Invalid exam context"}), 400

    # 임시 파일로 오디오 저장
    with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as temp_audio:
        audio_file.save(temp_audio.name)
        temp_filename = temp_audio.name

    try:
        from app.services.speech_service import (
            build_pronunciation_feedback,
            calculate_pronunciation_accuracy,
            transcribe_audio,
        )

        # 오디오 파일 텍스트 변환
        result = transcribe_audio(temp_filename)
        transcribed_text = result["text"]

        # 정확도 계산 (긴 텍스트용)
        accuracy, details = calculate_pronunciation_accuracy(
            transcribed_text, text_to_compare
        )
        feedback = build_pronunciation_feedback(transcribed_text, text_to_compare)

        if exam_mode:
            store_story_exam_speaking_score(chapter_id, story_id, accuracy)
            feedback = {
                "summary": feedback.get("summary", "말하기 결과를 확인했습니다.")
            }
            details = f"텍스트 유사도 기반 말하기 점수: {accuracy:.1f}점"

        # 파일 삭제
        os.unlink(temp_filename)

        return jsonify(
            {
                "success": True,
                "transcribed_text": transcribed_text,
                "original_text": None if exam_mode else text_to_compare,
                "accuracy": accuracy,
                "details": details,
                "feedback": feedback,
                "processing_time": result.get("processing_time", 0),
            }
        )

    except Exception as e:
        # 임시 파일 삭제
        if os.path.exists(temp_filename):
            os.unlink(temp_filename)
        print(f"Story 음성 처리 에러: {str(e)}")
        return jsonify(
            {"error": "음성 처리 중 오류가 발생했습니다. 다시 시도해 주세요."}
        ), 500


@login_required
def save_progress():
    from app.services.school_activity import record_story, score_fields

    data = get_json_payload()
    story_id = parse_positive_int(data.get("story_id"))
    try:
        speaking_score, english_writing_score, korean_writing_score = score_fields(data)
    except ValueError as error:
        return jsonify({"success": False, "error": str(error)}), 400

    if not story_id:
        return jsonify(
            {"success": False, "error": "학습 정보가 올바르지 않습니다."}
        ), 400

    story = db.session.get(Story, story_id)
    if not story:
        return jsonify({"success": False, "error": "존재하지 않는 스토리입니다."}), 404

    # 총점 계산 - 말하기, 영어 쓰기, 한글 쓰기 평균
    total_score = (speaking_score + english_writing_score + korean_writing_score) // 3

    # 기존 진도 확인
    progress = StoryProgress.query.filter_by(
        user_id=current_user.id, story_id=story_id
    ).first()

    if progress:
        # 기존 진도 업데이트
        progress.speaking_score = speaking_score
        progress.english_writing_score = english_writing_score
        progress.korean_writing_score = korean_writing_score
        progress.total_score = total_score
        progress.last_studied_at = datetime.utcnow()
        progress.study_count += 1

        # 모든 점수가 80점 이상이면 학습 완료로 표시
        if (
            speaking_score >= 80
            and english_writing_score >= 80
            and korean_writing_score >= 80
        ):
            progress.status = 2  # 학습 완료
        else:
            progress.status = 1  # 학습 중
    else:
        # 새 진도 생성
        progress = StoryProgress(
            user_id=current_user.id,
            story_id=story_id,
            speaking_score=speaking_score,
            english_writing_score=english_writing_score,
            korean_writing_score=korean_writing_score,
            total_score=total_score,
            status=2
            if (
                speaking_score >= 80
                and english_writing_score >= 80
                and korean_writing_score >= 80
            )
            else 1,
        )
        db.session.add(progress)

    record_story(current_user.id, story, total_score, progress.status == 2)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify(
            {
                "success": False,
                "error": "결과를 저장하지 못했습니다. 다시 시도해주세요.",
            }
        ), 409
    return jsonify(
        {"success": True, "status": progress.status, "total_score": total_score}
    )


# === 인증시험 관련 라우트들 ===


@login_required
def api_chapters(grade, semester=None):
    """챕터 데이터를 JSON으로 반환하는 API"""
    chapters = (
        get_semester_chapters(grade, semester)
        if semester
        else get_visible_grade_chapters(grade)
    )
    chapter_progress = build_chapter_progress(chapters)

    chapters_data = []
    for chapter in chapters:
        chapters_data.append(
            {
                "id": chapter.id,
                "title": chapter.title,
                "order": chapter.order,
                "progress": chapter_progress[chapter.id],
            }
        )

    return jsonify({"success": True, "chapters": chapters_data})
