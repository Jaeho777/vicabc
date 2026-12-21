"""Existing Bible certification flow; policy preserved during the code split."""

from datetime import datetime

import pytz
from flask import flash, jsonify, redirect, render_template, session, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models.chapter import Chapter
from app.models.story import Story
from app.models.story_certification import StoryCertification

from .catalog import (
    ELEMENTARY_GRADES,
    build_previous_exam_results,
    get_elementary_grade_counts,
    get_semester_chapters,
    get_visible_grade_chapters,
)
from .state import (
    calculate_text_similarity_score,
    get_json_payload,
    get_story_exam_story,
    normalize_score,
    parse_positive_int,
    story_exam_results_key,
    story_exam_session_key,
    story_exam_speaking_key,
)


@login_required
def evaluate_exam_writing():
    data = get_json_payload()
    chapter_id = parse_positive_int(data.get("chapter_id"))
    story_id = parse_positive_int(data.get("story_id"))
    english_input = data.get("english_input", "")
    korean_input = data.get("korean_input", "")

    if not chapter_id or not story_id:
        return jsonify(
            {"success": False, "error": "시험 정보가 올바르지 않습니다."}
        ), 400

    story = get_story_exam_story(chapter_id, story_id)
    if not story:
        return jsonify({"success": False, "error": "Invalid exam context"}), 400

    english_score = calculate_text_similarity_score(english_input, story.english_text)
    korean_score = calculate_text_similarity_score(korean_input, story.korean_text)

    return jsonify(
        {
            "success": True,
            "english_writing_score": english_score,
            "korean_writing_score": korean_score,
        }
    )


@login_required
def story_exam_index():
    return render_template(
        "story_exam/index.html",
        grades=ELEMENTARY_GRADES,
        grade_counts=get_elementary_grade_counts(),
    )


@login_required
def exam_grade_chapters(grade):
    chapters = get_visible_grade_chapters(grade)
    previous_results = build_previous_exam_results(chapters)

    return render_template(
        "story_exam/semester_chapters.html",
        grade=grade,
        semester=None,
        chapters=chapters,
        previous_results=previous_results,
    )


@login_required
def exam_semester_chapters(grade, semester):
    chapters = get_semester_chapters(grade, semester)
    previous_results = build_previous_exam_results(chapters)

    return render_template(
        "story_exam/semester_chapters.html",
        grade=grade,
        semester=semester,
        chapters=chapters,
        previous_results=previous_results,
    )


@login_required
def story_start_exam(chapter_id):
    """Story 인증시험 시작"""
    chapter = Chapter.query.get_or_404(chapter_id)
    stories = Story.query.filter_by(chapter_id=chapter_id).order_by(Story.order).all()

    if not stories:
        flash("이 챕터에 등록된 스토리가 없습니다.", "info")
        return redirect(url_for("story.story_exam_index"))

    if any(not story.audio_filename for story in stories):
        flash(
            "이 챕터에는 시험용 음원이 없는 스토리가 있어 시험을 시작할 수 없습니다.",
            "warning",
        )
        return redirect(url_for("story.exam_grade_chapters", grade=chapter.grade))

    # 세션에 시험 정보 저장
    session_key = story_exam_session_key(chapter_id)
    results_key = story_exam_results_key(chapter_id)
    speaking_key = story_exam_speaking_key(chapter_id)

    # 스토리 ID 목록을 순서대로 세션에 저장 (랜덤 없음)
    story_ids = [s.id for s in stories]
    session[session_key] = story_ids
    session[results_key] = {}
    session[speaking_key] = {}

    # 첫 번째 스토리로 리다이렉트
    return redirect(
        url_for("story.story_take_exam", chapter_id=chapter_id, story_index=1)
    )


@login_required
def story_take_exam(chapter_id, story_index):
    """Story 인증시험 스토리별 시험 페이지"""
    chapter = Chapter.query.get_or_404(chapter_id)

    # 세션에서 스토리 ID 목록 가져오기
    session_key = story_exam_session_key(chapter_id)
    if session_key not in session:
        return redirect(url_for("story.story_start_exam", chapter_id=chapter_id))

    story_ids = session[session_key]
    total_stories = len(story_ids)
    if total_stories == 0:
        flash("시험 정보를 다시 불러와 주세요.", "warning")
        return redirect(url_for("story.story_start_exam", chapter_id=chapter_id))

    # 인덱스 조정 (세션 인덱스는 0부터 시작)
    array_index = story_index - 1
    if array_index < 0 or array_index >= total_stories:
        array_index = 0

    story_id = story_ids[array_index]
    story = db.session.get(Story, story_id)
    if not story or story.chapter_id != chapter_id:
        flash("시험 스토리를 불러오지 못했습니다.", "danger")
        return redirect(url_for("story.story_start_exam", chapter_id=chapter_id))

    if not story.audio_filename:
        flash(
            "이 스토리는 시험용 음원이 등록되지 않아 시험을 진행할 수 없습니다.",
            "warning",
        )
        return redirect(url_for("story.exam_grade_chapters", grade=chapter.grade))

    # 다음 스토리 인덱스 계산
    next_index = story_index + 1 if story_index < total_stories else 0

    # 결과 저장 키 생성
    results_key = story_exam_results_key(chapter_id)
    if results_key not in session:
        session[results_key] = {}

    return render_template(
        "story_exam/exam_story.html",
        chapter=chapter,
        story=story,
        story_number=story_index,
        total_stories=total_stories,
        next_index=next_index,
        is_last_story=(next_index == 0),
    )


@login_required
def save_story_exam_result():
    """Story 시험 결과 저장 (AJAX)"""
    data = get_json_payload()
    chapter_id = parse_positive_int(data.get("chapter_id"))
    story_id = parse_positive_int(data.get("story_id"))
    english_input = data.get("english_input", "")
    korean_input = data.get("korean_input", "")

    if not chapter_id or not story_id:
        return jsonify(
            {"success": False, "error": "시험 정보가 올바르지 않습니다."}
        ), 400

    story = get_story_exam_story(chapter_id, story_id)
    if not story:
        return jsonify(
            {"success": False, "error": "유효하지 않은 시험 요청입니다."}
        ), 400

    speaking_scores = session.get(story_exam_speaking_key(chapter_id), {})
    speaking_score = normalize_score(speaking_scores.get(str(story_id), 0))
    english_writing_score = calculate_text_similarity_score(
        english_input, story.english_text
    )
    korean_writing_score = calculate_text_similarity_score(
        korean_input, story.korean_text
    )

    # 총점 계산 (말하기 40%, 영어 쓰기 30%, 한글 쓰기 30%)
    total_score = round(
        speaking_score * 0.4 + english_writing_score * 0.3 + korean_writing_score * 0.3
    )

    # 결과를 세션에 저장
    results_key = story_exam_results_key(chapter_id)
    if results_key not in session:
        session[results_key] = {}

    session[results_key][str(story_id)] = {
        "speaking_score": speaking_score,
        "english_writing_score": english_writing_score,
        "korean_writing_score": korean_writing_score,
        "total_score": total_score,
        "passed": total_score >= 80,  # 80점 이상이면 합격으로 간주
    }

    # session 변경사항을 저장
    session.modified = True

    return jsonify(
        {
            "success": True,
            "speaking_score": speaking_score,
            "english_writing_score": english_writing_score,
            "korean_writing_score": korean_writing_score,
            "total_score": total_score,
        }
    )


@login_required
def story_exam_result(chapter_id):
    """Story 시험 결과 페이지"""
    chapter = Chapter.query.get_or_404(chapter_id)

    # 세션에서 결과 가져오기
    session_key = story_exam_session_key(chapter_id)
    results_key = story_exam_results_key(chapter_id)
    if results_key not in session or session_key not in session:
        flash("시험 결과를 찾을 수 없습니다.", "danger")
        return redirect(url_for("story.story_exam_index"))

    results = session[results_key]
    story_ids = session[session_key]

    # 총점 및 합격 여부 계산
    total_stories = len(story_ids)
    if total_stories == 0:
        flash("시험 결과를 찾을 수 없습니다.", "danger")
        return redirect(url_for("story.story_exam_index"))

    missing_story_ids = [
        story_id for story_id in story_ids if str(story_id) not in results
    ]
    if missing_story_ids:
        first_missing_story_id = missing_story_ids[0]
        first_missing_index = story_ids.index(first_missing_story_id) + 1
        flash("모든 스토리를 제출한 뒤 결과를 볼 수 있습니다.", "warning")
        return redirect(
            url_for(
                "story.story_take_exam",
                chapter_id=chapter_id,
                story_index=first_missing_index,
            )
        )

    passed_stories = sum(1 for r in results.values() if r.get("passed", False))
    overall_score = (
        sum(r.get("total_score", 0) for r in results.values()) // total_stories
    )

    # 100% 정답이면 합격, 그렇지 않으면 불합격
    is_passed = passed_stories == total_stories

    korea_tz = pytz.timezone("Asia/Seoul")
    korea_time = datetime.now(korea_tz)

    stories = Story.query.filter(Story.id.in_(story_ids)).order_by(Story.order).all()
    stories_by_id = {story.id: story for story in stories}

    story_result_rows = []
    for story_id in story_ids:
        story = stories_by_id.get(story_id)
        if not story:
            continue

        result = results.get(str(story_id), {})
        story_result_rows.append(
            {
                "order": story.order,
                "english_text": story.english_text,
                "korean_text": story.korean_text,
                "speaking_score": result.get("speaking_score", 0),
                "english_writing_score": result.get("english_writing_score", 0),
                "korean_writing_score": result.get("korean_writing_score", 0),
                "total_score": result.get("total_score", 0),
                "passed": result.get("passed", False),
            }
        )
    story_result_rows.sort(key=lambda row: row["order"])

    certification = StoryCertification(
        user_id=current_user.id,
        level_id=None,
        chapter_id=chapter.id,
        passed=is_passed,
        score=overall_score,
        exam_date=korea_time,
    )
    db.session.add(certification)

    db.session.commit()

    # 세션에서 시험 데이터 삭제
    if results_key in session:
        del session[results_key]

    if session_key in session:
        del session[session_key]
    speaking_key = story_exam_speaking_key(chapter_id)
    if speaking_key in session:
        del session[speaking_key]

    return render_template(
        "story_exam/exam_result.html",
        chapter=chapter,
        overall_score=overall_score,
        total_stories=total_stories,
        passed_stories=passed_stories,
        is_passed=is_passed,
        story_result_rows=story_result_rows,
    )
