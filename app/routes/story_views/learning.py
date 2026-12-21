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
from app.services.bible_images import story_pictures, story_visuals

from .catalog import (
    ELEMENTARY_GRADES,
    build_chapter_progress,
    chapter_image_path,
    chapter_image_paths,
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
    grade_chapters = get_elementary_grade_chapters()
    return render_template(
        "story/index.html",
        grades=ELEMENTARY_GRADES,
        grade_counts={
            grade: len(chapters) for grade, chapters in grade_chapters.items()
        },
        chapter_options={
            grade: [chapter.order for chapter in chapters]
            for grade, chapters in grade_chapters.items()
        },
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


@login_required
def grade_chapters(grade):
    chapters = get_visible_grade_chapters(grade)
    chapter_progress = build_chapter_progress(chapters)

    return render_template(
        "story/semester_chapters.html",
        grade=grade,
        semester=None,
        chapters=chapters,
        chapter_image_paths=chapter_image_paths(chapters),
        chapter_progress=chapter_progress,
        latest_learning=get_latest_story_learning(),
    )


@login_required
def semester_chapters(grade, semester):
    chapters = get_semester_chapters(grade, semester)
    chapter_progress = build_chapter_progress(chapters)

    return render_template(
        "story/semester_chapters.html",
        grade=grade,
        semester=semester,
        chapters=chapters,
        chapter_image_paths=chapter_image_paths(chapters),
        chapter_progress=chapter_progress,
        latest_learning=get_latest_story_learning(),
    )


@login_required
def chapter_stories(chapter_id):
    """특정 챕터의 스토리 목록"""
    chapter = Chapter.query.get_or_404(chapter_id)
    stories = Story.query.filter_by(chapter_id=chapter_id).order_by(Story.order).all()

    # 사용자의 스토리 학습 상태 가져오기
    story_progress = {}

    for story in stories:
        progress = StoryProgress.query.filter_by(
            user_id=current_user.id, story_id=story.id
        ).first()

        if progress:
            story_progress[story.id] = {
                "status": progress.status,
                "total_score": progress.total_score,
            }

    # 완료된 스토리 수 계산
    completed_stories = sum(
        1 for progress in story_progress.values() if progress["status"] == 2
    )
    total_stories = len(stories)
    resume_story_order = 1
    story_ids = [story.id for story in stories]
    if story_ids:
        latest_chapter_progress = (
            StoryProgress.query.filter(
                StoryProgress.user_id == current_user.id,
                StoryProgress.story_id.in_(story_ids),
            )
            .order_by(StoryProgress.last_studied_at.desc())
            .first()
        )
        if latest_chapter_progress:
            latest_story = next(
                (
                    story
                    for story in stories
                    if story.id == latest_chapter_progress.story_id
                ),
                None,
            )
            if latest_story:
                resume_story_order = latest_story.order

    return render_template(
        "story/chapter_stories.html",
        chapter=chapter,
        chapter_image_path=chapter_image_path(chapter.grade, chapter.order),
        stories=stories,
        story_progress=story_progress,
        total_stories=total_stories,
        completed_stories=completed_stories,
        resume_story_order=resume_story_order,
    )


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

    # 다음 스토리 인덱스 계산
    next_index = story_index + 1 if story_index < total_stories else 1

    return render_template(
        "story/practice_story.html",
        chapter=chapter,
        story_image_paths=story_pictures(
            chapter.grade, chapter.order, story.order, story.english_text
        ),
        story_visuals=story_visuals(
            chapter.grade, chapter.order, story.order, story.english_text
        ),
        story=story,
        story_number=story_index,
        total_stories=total_stories,
        next_index=next_index,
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
