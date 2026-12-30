from sqlalchemy import func
from flask import Blueprint, render_template, request, flash, redirect, url_for
from flask_login import login_required, current_user
from app.extensions import db
from app.models.level import Level
from app.models.vocabulary import Vocabulary
from app.routes.admin import admin_required, admin_level_required
from flask import session
from datetime import datetime

from app.models.user_progress import UserProgress
from app.services.lessons import level_info, part_of_speech, word_picture
from app.services.voca_courses import course_list, deleted_courses, exam_results


voca_bp = Blueprint('voca', __name__, url_prefix='/voca')


@voca_bp.context_processor
def word_helpers():
    return {'word_picture': word_picture, 'part_of_speech': part_of_speech}


@voca_bp.route('/')
@login_required
def index():
    is_top_admin = current_user.is_admin and current_user.admin_type == 'A'
    return render_template(
        'voca/index.html',
        courses=course_list(current_user.id),
        # Moving a course to the trash and back stays with the top administrator.
        deleted_courses=deleted_courses() if is_top_admin else [],
        is_top_admin=is_top_admin,
    )


@voca_bp.route('/level/<int:level_id>')
@login_required
def voca_level_words(level_id):
    level = Level.query.filter(
        Level.id == level_id,
        Level.deleted_at.is_(None),
    ).first_or_404()
    vocabularies = (
        Vocabulary.query
        .filter_by(level_id=level_id)
        .order_by(Vocabulary.id.asc())
        .all()
    )
    
    # 사용자의 단어 학습 상태 가져오기
    from app.models.user_progress import UserProgress
    
    # 단어별 학습 상태를 저장할 딕셔너리
    vocabulary_progress = {}
    
    # 현재 사용자의 이 레벨에 대한 모든 진도 정보 가져오기
    progress_entries = UserProgress.query.filter(
        UserProgress.user_id == current_user.id,
        UserProgress.vocabulary_id.in_([v.id for v in vocabularies])
    ).all()
    
    # 단어별 학습 상태 매핑
    for entry in progress_entries:
        vocabulary_progress[entry.vocabulary_id] = {
            'status': entry.status,
            'total_score': entry.total_score
        }
    
    # 완료된 단어 수 계산
    completed_words = sum(1 for entry in progress_entries if entry.status == 2)
    total_words = len(vocabularies)
    return render_template('voca/voca_level_words.html',
                           level=level,
                           lesson=level_info(level),
                           vocabularies=vocabularies,
                           vocabulary_progress=vocabulary_progress,
                           total_words=total_words,
                           completed_words=completed_words,
                           exam_result=exam_results(current_user.id, level.id).get(level.id))


@voca_bp.route('/level/<int:level_id>/practice')
@voca_bp.route('/level/<int:level_id>/practice/<int:word_index>')
@voca_bp.route('/level/<int:level_id>/practice/word/<int:vocabulary_id>')
@login_required
def level_practice(level_id, word_index=None, vocabulary_id=None):
    # 레벨 정보 가져오기
    level = Level.query.filter(
        Level.id == level_id,
        Level.deleted_at.is_(None),
    ).first_or_404()
    
    # 해당 레벨의 단어들 가져오기
    vocabularies = Vocabulary.query.filter_by(level_id=level_id).all()
    
    if not vocabularies:
        flash('이 레벨에 등록된 단어가 없습니다.', 'info')
        return redirect(url_for('voca.voca_level_words', level_id=level_id))
    
    # 세션에 단어 목록이 없으면 초기화
    session_key = f'level_{level_id}_words'
    
    if session_key not in session:
        # 단어 ID 목록을 랜덤하게 섞어서 세션에 저장
        import random
        vocabulary_ids = [v.id for v in vocabularies]
        random.shuffle(vocabulary_ids)
        session[session_key] = vocabulary_ids
    
    # 총 단어 수
    total_words = len(vocabularies)
    
    if vocabulary_id is not None:
        vocabulary = Vocabulary.query.filter_by(
            id=vocabulary_id,
            level_id=level_id
        ).first_or_404()
        array_index = session[session_key].index(vocabulary_id)
        word_number = array_index + 1
    # word_index가 지정되지 않았으면 랜덤 인덱스 생성
    elif word_index is None:
        import random
        random_vocabulary = random.choice(vocabularies)
        vocabulary = random_vocabulary
        word_number = 1
    else:
        # 인덱스 조정 (세션 인덱스는 0부터 시작)
        array_index = word_index - 1
        if array_index < 0 or array_index >= len(session[session_key]):
            array_index = 0
        vocabulary_id = session[session_key][array_index]
        vocabulary = db.session.get(Vocabulary, vocabulary_id)
        word_number = word_index
    
    # 다음 단어 인덱스 계산
    next_index = word_number + 1 if word_number < total_words else 1
    lesson = level_info(level)

    return render_template('voca/practice_word.html',
                          level=level,
                          lesson=lesson,
                          vocabulary=vocabulary,
                          picture=word_picture(vocabulary.word) or lesson['picture'],
                          word_number=word_number,
                          total_words=total_words,
                          next_index=next_index)


import os
import tempfile
from flask import request, jsonify

@voca_bp.route('/process_audio', methods=['POST'])
@login_required
def process_audio():
    if 'audio' not in request.files:
        return jsonify({'error': 'No audio file provided'}), 400
    
    audio_file = request.files['audio']
    word_to_compare = request.form.get('word', '')
    
    # 임시 파일로 오디오 저장
    with tempfile.NamedTemporaryFile(delete=False, suffix='.webm') as temp_audio:
        audio_file.save(temp_audio.name)
        temp_filename = temp_audio.name
    
    try:
        from app.services.speech_service import transcribe_audio, calculate_pronunciation_accuracy
        
        # 오디오 파일 텍스트 변환
        result = transcribe_audio(temp_filename)
        transcribed_text = result["text"]
        
        # 정확도 계산
        accuracy, details = calculate_pronunciation_accuracy(transcribed_text, word_to_compare)
        
        # 파일 삭제
        os.unlink(temp_filename)
        
        return jsonify({
            'success': True,
            'transcribed_text': transcribed_text,
            'original_word': word_to_compare,
            'accuracy': accuracy,
            'details': details,
            'processing_time': result.get("processing_time", 0)
        })
        
    except Exception as e:
        # 임시 파일 삭제
        if os.path.exists(temp_filename):
            os.unlink(temp_filename)
        return jsonify({'error': str(e)}), 500
    

@voca_bp.route('/save_progress', methods=['POST'])
@login_required
def save_progress():
    from app.services.school_activity import record_word, score_fields
    data = request.get_json(silent=True)
    try:
        speaking_score, english_writing_score, korean_writing_score = score_fields(data)
        vocabulary_id = int(data.get('vocabulary_id', 0))
    except (ValueError, TypeError, OverflowError):
        return jsonify({'success': False, 'error': '학습 항목과 0~100 사이의 점수를 확인해주세요.'}), 400
    word = db.session.get(Vocabulary, vocabulary_id)
    if not word or word.level.deleted_at:
        return jsonify({'success': False, 'error': '학습할 수 없는 단어입니다.'}), 404
    
    # 총점 계산 - 듣기 점수 제외하고 말하기, 영어 쓰기, 한글 쓰기 평균
    total_score = (speaking_score + english_writing_score + korean_writing_score) // 3
    
    # 기존 진도 확인
    progress = UserProgress.query.filter_by(
        user_id=current_user.id,
        vocabulary_id=vocabulary_id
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
        if speaking_score >= 80 and english_writing_score >= 80 and korean_writing_score >= 80:
            progress.status = 2  # 학습 완료
        else:
            progress.status = 1  # 학습 중
    else:
        # 새 진도 생성
        progress = UserProgress(
            user_id=current_user.id,
            vocabulary_id=vocabulary_id,
            speaking_score=speaking_score,
            english_writing_score=english_writing_score,
            korean_writing_score=korean_writing_score,
            total_score=total_score,
            status=2 if (speaking_score >= 80 and english_writing_score >= 80 and korean_writing_score >= 80) else 1
        )
        db.session.add(progress)
    
    record_word(current_user.id, word, total_score, progress.status == 2)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        return jsonify({'success': False, 'error': '결과를 저장하지 못했습니다. 다시 시도해주세요.'}), 409
    return jsonify({'success': True, 'status': progress.status, 'total_score': total_score})
