import json
import os
import tempfile
from datetime import datetime

import pytz
from flask import Blueprint, abort, jsonify, redirect, render_template, request, session, url_for
from flask_login import current_user, login_required

from app.extensions import db
from app.models.village_certification import VillageCertification
from app.models.village_progress import VillageProgress
from app.services.lessons import lesson_info, short_date
from app.services.village_content import get_village
from app.services.village_courses import course_cards, course_results, positions, score_text
from app.services.speech_service import (
    build_pronunciation_feedback,
    calculate_pronunciation_accuracy,
    transcribe_audio,
)
from app.services.village_service import (
    INTRO_PROMPT,
    MAX_TURNS,
    evaluate_response,
    get_next_prompt,
    summarize_level,
)


village_bp = Blueprint("village", __name__, url_prefix="/village")


@village_bp.context_processor
def village_helpers():
    return {"score_text": score_text}


@village_bp.after_request
def private_village_response(response):
    # Authenticated learning pages include session-bound tokens and results.
    response.cache_control.private = True
    response.cache_control.no_store = True
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@village_bp.route("/<int:village_number>/certification", methods=["GET", "POST"])
@login_required
def course_certification(village_number):
    from app.services.school_security import csrf_token, validate_csrf
    from app.services.village_assessment import pending_attempt, start_attempt, PASS_SCORE

    village = get_village(village_number)
    if not village:
        abort(404)
    if request.method == "POST":
        validate_csrf()
        attempt = start_attempt(current_user.id, village_number)
        db.session.commit()
        return redirect(url_for("village.course_attempt", attempt_id=attempt.id), code=303)
    return render_template(
        "village/course_certification.html", village=village,
        lesson=lesson_info(village_number), pass_score=PASS_SCORE, expired=False,
        pending=pending_attempt(current_user.id, village_number),
        result=course_results(current_user.id, village_number).get(village_number),
        school_token=csrf_token(),
    )


def _own_course_attempt(attempt_id):
    from app.models.village_course_attempt import VillageCourseAttempt

    return VillageCourseAttempt.query.filter_by(
        id=attempt_id, user_id=current_user.id
    ).first_or_404()


@village_bp.route("/certification/<int:attempt_id>")
@login_required
def course_attempt(attempt_id):
    from app.services.school_security import csrf_token
    from app.services.village_assessment import state

    attempt = _own_course_attempt(attempt_id)
    assessment = state(attempt)
    page = "certification" if assessment["expired"] else (
        "result" if assessment["completed"] else "attempt")
    response = render_template(
        f"village/course_{page}.html",
        village=get_village(attempt.village_number),
        lesson=lesson_info(attempt.village_number), pass_score=assessment["pass_score"],
        assessment=assessment, school_token=csrf_token(),
        expired=assessment["expired"], pending=None, result=None,
    )
    return response, 200, {"Cache-Control": "private, no-store"}


@village_bp.route("/certification/<int:attempt_id>/answers", methods=["POST"])
@login_required
def course_answer(attempt_id):
    from app.services.school_security import validate_csrf
    from app.services.village_assessment import (
        AssessmentConflict, MAX_AUDIO_BYTES, save_answer, state,
    )

    if request.content_length is None:
        return jsonify(error="녹음 파일 크기를 확인할 수 없습니다."), 411
    if request.content_length > MAX_AUDIO_BYTES + 65536:
        return jsonify(error="녹음 파일은 8MB까지 전송할 수 있습니다."), 413
    validate_csrf()
    attempt = _own_course_attempt(attempt_id)
    try:
        revision = int(request.form.get("revision", ""))
    except (TypeError, ValueError):
        return jsonify(error="문제 번호가 올바르지 않습니다."), 400
    current = state(attempt)
    if current["completed"] or current["expired"] or revision != attempt.revision:
        return jsonify(error="시험 상태가 변경되었습니다. 화면을 새로고침해 주세요."), 409
    audio = request.files.get("audio")
    if not audio or audio.mimetype not in {
        "audio/webm", "video/webm", "audio/ogg", "audio/wav", "audio/x-wav",
        "audio/mp4", "audio/mpeg",
    }:
        return jsonify(error="지원되는 녹음 파일을 보내 주세요."), 400
    payload = audio.stream.read(MAX_AUDIO_BYTES + 1)
    if len(payload) > MAX_AUDIO_BYTES:
        return jsonify(error="녹음 파일은 8MB까지 전송할 수 있습니다."), 413
    if not payload:
        return jsonify(error="녹음 내용이 없습니다."), 400
    filename = None
    try:
        with tempfile.NamedTemporaryFile(delete=False, suffix=".audio") as recording:
            filename = recording.name
            recording.write(payload)
        # Don't hold a read transaction while local speech recognition runs.
        db.session.rollback()
        transcript = transcribe_audio(filename)["text"]
        attempt = _own_course_attempt(attempt_id)
        result = save_answer(attempt, revision, transcript)
        db.session.commit()
        return jsonify(success=True, **result), 200, {"Cache-Control": "private, no-store"}
    except AssessmentConflict as exc:
        db.session.rollback()
        return jsonify(error=str(exc)), 409
    except Exception:
        db.session.rollback()
        from flask import current_app

        current_app.logger.exception("Course assessment processing failed")
        return jsonify(error="음성 처리에 실패했습니다. 같은 문제를 다시 녹음해 주세요."), 503
    finally:
        if filename and os.path.exists(filename):
            os.unlink(filename)


def ensure_village_certification_table():
    VillageCertification.__table__.create(bind=db.engine, checkfirst=True)


def ensure_village_progress_table():
    VillageProgress.__table__.create(bind=db.engine, checkfirst=True)


def get_latest_village_result(user_id):
    try:
        return (
            VillageCertification.query.filter_by(user_id=user_id)
            .order_by(VillageCertification.exam_date.desc())
            .first()
        )
    except Exception as exc:
        print(f"Village 결과 조회 오류: {exc}")
        return None


@village_bp.route("/")
@login_required
def index():
    # Certification starts inside each lesson, so the old exam list is this list.
    if request.args.get("mode") == "certification":
        return redirect(url_for("village.index"))
    grades, place = course_cards(current_user.id)
    return render_template(
        "village/index.html", grades=grades, place=place,
        latest_result=get_latest_village_result(current_user.id), short_date=short_date,
    )


def _open_village(village_number):
    village = get_village(village_number)
    if not village or not village["lessons"] or not lesson_info(village_number):
        abort(404)
    return village


@village_bp.route("/<int:village_number>")
@login_required
def detail(village_number):
    village = _open_village(village_number)
    return render_template(
        "village/detail.html", village=village, lesson=lesson_info(village_number),
        talk=positions(current_user.id).get(village_number),
        result=course_results(current_user.id, village_number).get(village_number),
    )


@village_bp.route("/<int:village_number>/talk/<int:lesson_number>")
@login_required
def talk(village_number, lesson_number):
    """듣고 말하고 쓰는 대화 연습. 열어 본 대화는 화면에서 save_progress 로 저장한다."""
    village = _open_village(village_number)
    if not 1 <= lesson_number <= len(village["lessons"]):
        abort(404)
    talks = [
        {
            "ask": item["dialogue_lines"][0]["text"], "say": item["dialogue_lines"][1]["text"],
            "answer": item["base_reference_text"], "words": item["practice_keywords"],
            "audio": url_for("static", filename=item["base_audio_path"]),
            "example": url_for("static", filename=item["practice_audio_path"]),
            "picture": url_for("static", filename=item["image_path"]) if item["image_path"] else None,
        }
        for item in village["lessons"]
    ]
    return render_template(
        "village/talk.html", village=village, lesson=lesson_info(village_number),
        talks=talks, start=lesson_number,
    )


@village_bp.route("/save_progress", methods=["POST"])
@login_required
def save_progress():
    data = request.get_json(silent=True) or {}

    try:
        village_number = int(data.get("village_number", 0))
        lesson_number = int(data.get("lesson_number", 0))
    except (TypeError, ValueError):
        return jsonify({"success": False, "error": "학습 위치가 올바르지 않습니다."}), 400

    village = get_village(village_number)
    if not village:
        return jsonify({"success": False, "error": "존재하지 않는 Village입니다."}), 404

    max_lesson = len(village["lessons"])
    if lesson_number < 1 or lesson_number > max_lesson:
        return jsonify({"success": False, "error": "Lesson 번호가 올바르지 않습니다."}), 400

    try:
        ensure_village_progress_table()
        progress = VillageProgress.query.filter_by(
            user_id=current_user.id,
            village_number=village_number,
        ).first()

        if progress:
            progress.lesson_number = lesson_number
            progress.last_studied_at = datetime.utcnow()
            progress.study_count += 1
        else:
            progress = VillageProgress(
                user_id=current_user.id,
                village_number=village_number,
                lesson_number=lesson_number,
                study_count=1,
            )
            db.session.add(progress)

        from app.services.school_activity import record_learning
        record_learning(current_user.id, 'village', f'{village_number}:{lesson_number}', f'Village {village_number}', lesson_number, action='viewed')
        db.session.commit()
    except Exception as exc:
        db.session.rollback()
        print(f"Village 진도 저장 오류: {exc}")
        return jsonify({"success": False, "error": "학습 위치 저장 중 오류가 발생했습니다."}), 500

    return jsonify(
        {
            "success": True,
            "village_number": progress.village_number,
            "lesson_number": progress.lesson_number,
        }
    )


@village_bp.route("/exam")
@login_required
def exam():
    return render_template(
        "village/exam.html", max_turns=MAX_TURNS, short_date=short_date,
        latest_result=get_latest_village_result(current_user.id),
    )


@village_bp.route("/exam/talk")
@login_required
def exam_talk():
    session["village_exam"] = {
        "turn_index": 0,
        "current_prompt": INTRO_PROMPT,
        "question_key": "greeting",
        "history": [],
    }
    session.modified = True

    return render_template(
        "village/exam_talk.html", initial_prompt=INTRO_PROMPT, max_turns=MAX_TURNS,
    )


@village_bp.route("/practice_audio", methods=["POST"])
@login_required
def practice_audio():
    if "audio" not in request.files:
        return jsonify({"error": "No audio file provided"}), 400

    reference_text = (request.form.get("reference_text") or "").strip()
    if not reference_text:
        return jsonify({"error": "비교할 기준 문장이 없습니다."}), 400

    audio_file = request.files["audio"]
    with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as temp_audio:
        audio_file.save(temp_audio.name)
        temp_filename = temp_audio.name

    try:
        result = transcribe_audio(temp_filename)
        transcribed_text = result["text"]
        accuracy, details = calculate_pronunciation_accuracy(transcribed_text, reference_text)
        feedback = build_pronunciation_feedback(transcribed_text, reference_text)
    except Exception as exc:
        if os.path.exists(temp_filename):
            os.unlink(temp_filename)
        print(f"Village 학습 음성 처리 오류: {exc}")
        return jsonify({"error": "음성 처리 중 오류가 발생했습니다. 다시 시도해 주세요."}), 500

    if os.path.exists(temp_filename):
        os.unlink(temp_filename)

    return jsonify(
        {
            "success": True,
            "transcribed_text": transcribed_text,
            "reference_text": reference_text,
            "accuracy": accuracy,
            "details": details,
            "feedback_summary": feedback["summary"],
            "matched_words": feedback["matched_words"],
            "missing_words": feedback["missing_words"],
            "extra_words": feedback["extra_words"],
        }
    )


@village_bp.route("/process_audio", methods=["POST"])
@login_required
def process_audio():
    if "audio" not in request.files:
        return jsonify({"error": "No audio file provided"}), 400

    exam_state = session.get("village_exam")
    if not exam_state:
        return jsonify({"error": "시험 세션이 없습니다. 다시 시작해주세요."}), 400

    audio_file = request.files["audio"]
    with tempfile.NamedTemporaryFile(delete=False, suffix=".webm") as temp_audio:
        audio_file.save(temp_audio.name)
        temp_filename = temp_audio.name

    try:
        result = transcribe_audio(temp_filename)
        transcribed_text = result["text"]
    except Exception as exc:
        if os.path.exists(temp_filename):
            os.unlink(temp_filename)
        print(f"Village 음성 처리 오류: {exc}")
        return jsonify({"error": "음성 처리 중 오류가 발생했습니다. 다시 시도해 주세요."}), 500

    if os.path.exists(temp_filename):
        os.unlink(temp_filename)

    turn_index = exam_state.get("turn_index", 0)
    question_key = exam_state.get("question_key", "greeting")
    prompt_text = exam_state.get("current_prompt", INTRO_PROMPT)

    evaluation = evaluate_response(question_key, transcribed_text)

    history = exam_state.get("history", [])
    history.append(
        {
            "prompt": prompt_text,
            "response": transcribed_text,
            "score": evaluation["score"],
            "feedback": evaluation["feedback"],
        }
    )

    is_complete = turn_index + 1 >= MAX_TURNS
    if is_complete:
        overall_score = round(sum(item["score"] for item in history) / len(history)) if history else 0
        level_label, level_feedback = summarize_level(overall_score)
        passed = overall_score >= 75

        saved = False
        try:
            ensure_village_certification_table()
            korea_tz = pytz.timezone("Asia/Seoul")
            certification = VillageCertification(
                user_id=current_user.id,
                topic="daily conversation",
                level_label=level_label,
                passed=passed,
                score=overall_score,
                turn_count=len(history),
                transcript=json.dumps(history, ensure_ascii=False),
                feedback=level_feedback,
                exam_date=datetime.now(korea_tz),
            )
            db.session.add(certification)
            db.session.commit()
            saved = True
        except Exception as exc:
            db.session.rollback()
            print(f"Village 결과 저장 오류: {exc}")

        session.pop("village_exam", None)
        session.modified = True

        return jsonify(
            {
                "success": True,
                "completed": True,
                "transcribed_text": transcribed_text,
                "turn_score": evaluation["score"],
                "turn_feedback": evaluation["feedback"],
                "overall_score": overall_score,
                "level_label": level_label,
                "level_feedback": level_feedback,
                "passed": passed,
                "saved": saved,
                "history": history,
            }
        )

    next_prompt, next_key = get_next_prompt(turn_index, transcribed_text)
    exam_state["turn_index"] = turn_index + 1
    exam_state["current_prompt"] = next_prompt
    exam_state["question_key"] = next_key
    exam_state["history"] = history
    session["village_exam"] = exam_state
    session.modified = True

    return jsonify(
        {
            "success": True,
            "completed": False,
            "transcribed_text": transcribed_text,
            "turn_score": evaluation["score"],
            "turn_feedback": evaluation["feedback"],
            "next_prompt": next_prompt,
            "current_turn": turn_index + 1,
            "max_turns": MAX_TURNS,
            "history": history,
        }
    )
