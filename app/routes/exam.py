# app/routes/exam.py
from flask import Blueprint, abort, render_template, redirect, url_for, flash, request, session, jsonify
from flask_login import login_required, current_user
from app.extensions import db
from app.models.level import Level
from app.models.vocabulary import Vocabulary
from app.models.certification import Certification
from app.services.math_exam_data import get_math_exam, get_math_exams
from app.services.lessons import level_info, part_of_speech, word_picture
from app.services.voca_courses import exam_results
from datetime import datetime
import random
import pytz
import re
import unicodedata

exam_bp = Blueprint('exam', __name__, url_prefix='/exam')


@exam_bp.context_processor
def word_helpers():
    return {'part_of_speech': part_of_speech}


CIRCLED_DIGITS = str.maketrans({
    '①': '1',
    '②': '2',
    '③': '3',
    '④': '4',
    '⑤': '5',
})


def normalize_math_answer(value):
    """Normalize student answers for lightweight arithmetic grading."""
    value = unicodedata.normalize('NFKC', str(value or '')).strip().lower()
    value = value.translate(CIRCLED_DIGITS)
    value = value.replace('−', '-').replace('–', '-').replace('÷', '/')
    value = value.replace('，', ',').replace('、', ',')
    value = re.sub(r'(정답|답|입니다|이다)', '', value)
    value = re.sub(r'(명|원|마리|권|쪽|개|cm²|cm2|cm|mm|kg|g|l|m²|m2|m)', '', value)
    value = re.sub(r'\s+', '', value)
    value = value.replace(',', '')
    return value


def is_math_answer_correct(question, submitted_answer):
    acceptable_answers = [question.get('answer', '')]
    acceptable_answers.extend(question.get('accepted', []))
    normalized_submitted = normalize_math_answer(submitted_answer)
    normalized_answers = {normalize_math_answer(answer) for answer in acceptable_answers}
    return normalized_submitted in normalized_answers


def get_math_submitted_answer_display(question, submitted_answer):
    for choice in question.get('choices', []):
        if str(choice.get('value')) == str(submitted_answer):
            return f"{choice.get('label')} {choice.get('text')}"
    return submitted_answer


# How each workbook is introduced on the maths pages: picture and one line.
MATH_LOOKS = {
    'grade3-1': {'picture': 'number', 'text': '초등 3학년 1학기, 덧셈과 뺄셈'},
    'grade6-1': {'picture': 'pizza', 'text': '초등 6학년 1학기, 분수와 소수의 나눗셈'},
}


@exam_bp.route('/math')
@login_required
def math_index():
    latest_results = session.get('math_exam_latest_results', {})
    return render_template(
        'math_exam/index.html',
        exams=get_math_exams(),
        looks=MATH_LOOKS,
        latest_results=latest_results,
    )


@exam_bp.route('/math/<exam_id>/workbook')
@login_required
def math_workbook_start(exam_id):
    exam = get_math_exam(exam_id)
    if not exam or not exam.get('workbook'):
        abort(404)
    return redirect(url_for('exam.math_workbook_page', exam_id=exam_id, page_number=1))


@exam_bp.route('/math/<exam_id>/workbook/<int:page_number>')
@login_required
def math_workbook_page(exam_id, page_number):
    exam = get_math_exam(exam_id)
    if not exam or not exam.get('workbook'):
        abort(404)

    workbook = exam['workbook']
    page_count = workbook['page_count']
    if page_number < 1 or page_number > page_count:
        abort(404)

    page_filename = f"{workbook['static_directory']}/page-{page_number:03d}.webp"

    return render_template(
        'math_exam/workbook.html',
        exam=exam,
        workbook=workbook,
        page_number=page_number,
        page_filename=page_filename,
        look=MATH_LOOKS.get(exam_id, {}),
    )


@exam_bp.route('/math/<exam_id>', methods=['GET', 'POST'])
@login_required
def math_take_exam(exam_id):
    exam = get_math_exam(exam_id)
    if not exam:
        flash('수학시험을 찾을 수 없습니다.', 'danger')
        return redirect(url_for('exam.math_index'))

    if request.method == 'POST':
        graded_questions = []
        correct_count = 0

        for question in exam['questions']:
            submitted_answer = request.form.get(question['id'], '')
            is_correct = is_math_answer_correct(question, submitted_answer)
            if is_correct:
                correct_count += 1
            graded_question = dict(question)
            graded_question['submitted_answer'] = submitted_answer
            graded_question['submitted_answer_display'] = get_math_submitted_answer_display(question, submitted_answer)
            graded_question['is_correct'] = is_correct
            graded_questions.append(graded_question)

        total_questions = len(exam['questions'])
        score = round((correct_count / total_questions) * 100) if total_questions else 0
        passed = score >= 80

        latest_results = session.get('math_exam_latest_results', {})
        latest_results[exam_id] = {
            'score': score,
            'correct_count': correct_count,
            'total_questions': total_questions,
            'passed': passed,
            'submitted_at': datetime.now(pytz.timezone('Asia/Seoul')).strftime('%Y-%m-%d %H:%M'),
        }
        session['math_exam_latest_results'] = latest_results
        session.modified = True

        return render_template(
            'math_exam/result.html',
            exam=exam,
            questions=graded_questions,
            correct_count=correct_count,
            total_questions=total_questions,
            score=score,
            passed=passed,
        )

    return render_template(
        'math_exam/take.html',
        exam=exam,
        mode='exam',
        back=url_for('exam.math_index'),
        at=0,
        total=len(exam['questions']),
    )


@exam_bp.route('/voca')
@login_required
def voca_index():
    """예전 시험 목록 주소. 시험은 이제 각 과의 화면에서 시작한다."""
    return redirect(url_for('voca.index'))

@exam_bp.route('/voca/level/<int:level_id>/start')
@login_required
def voca_start_exam(level_id):
    """VOCA 인증시험 시작"""
    # 레벨 정보 가져오기
    level = Level.query.filter(
        Level.id == level_id,
        Level.deleted_at.is_(None),
    ).first_or_404()
    
    # 해당 레벨의 단어들 가져오기
    vocabularies = Vocabulary.query.filter_by(level_id=level_id).all()
    
    if not vocabularies:
        flash('이 레벨에 등록된 단어가 없습니다.', 'info')
        return redirect(url_for('voca.index'))
    
    # 세션에 시험 정보 저장
    session_key = f'exam_voca_level_{level_id}'
    
    # 단어 ID 목록을 랜덤하게 섞어서 세션에 저장
    vocabulary_ids = [v.id for v in vocabularies]
    random.shuffle(vocabulary_ids)
    session[session_key] = vocabulary_ids
    
    # 첫 번째 단어로 리다이렉트
    return redirect(url_for('exam.voca_take_exam', level_id=level_id, word_index=1))

@exam_bp.route('/voca/level/<int:level_id>/exam/<int:word_index>')
@login_required
def voca_take_exam(level_id, word_index):
    """VOCA 인증시험 단어별 시험 페이지"""
    # 레벨 정보 가져오기
    level = Level.query.filter(
        Level.id == level_id,
        Level.deleted_at.is_(None),
    ).first_or_404()
    
    # 세션에서 단어 ID 목록 가져오기
    session_key = f'exam_voca_level_{level_id}'
    if session_key not in session:
        return redirect(url_for('exam.voca_start_exam', level_id=level_id))
    
    vocabulary_ids = session[session_key]
    total_words = len(vocabulary_ids)
    
    # 인덱스 조정 (세션 인덱스는 0부터 시작)
    array_index = word_index - 1
    if array_index < 0 or array_index >= total_words:
        array_index = 0
    
    vocabulary_id = vocabulary_ids[array_index]
    vocabulary = db.session.get(Vocabulary, vocabulary_id)
    
    # 다음 단어 인덱스 계산
    next_index = word_index + 1 if word_index < total_words else 0
    
    # 결과 저장 키 생성
    results_key = f'exam_voca_results_{level_id}'
    if results_key not in session:
        session[results_key] = {}
    
    return render_template('voca_exam/exam_word.html',
                          level=level,
                          lesson=level_info(level),
                          vocabulary=vocabulary,
                          picture=word_picture(vocabulary.word) or level_info(level)['picture'],
                          word_number=word_index,
                          total_words=total_words,
                          next_index=next_index,
                          is_last_word=(next_index == 0))

@exam_bp.route('/save_voca_result', methods=['POST'])
@login_required
def save_voca_result():
    """VOCA 시험 결과 저장 (AJAX)"""
    data = request.json
    level_id = data.get('level_id')
    vocabulary_id = data.get('vocabulary_id')
    speaking_score = data.get('speaking_score', 0)
    english_writing_score = data.get('english_writing_score', 0)
    
    # 총점 계산 (말하기 50%, 영어 쓰기 50%)
    total_score = (speaking_score + english_writing_score) // 2
    
    # 결과를 세션에 저장
    results_key = f'exam_voca_results_{level_id}'
    if results_key not in session:
        session[results_key] = {}
    
    session[results_key][str(vocabulary_id)] = {
        'speaking_score': speaking_score,
        'english_writing_score': english_writing_score,
        'total_score': total_score,
        'passed': total_score >= 80  # 80점 이상이면 합격으로 간주
    }
    
    # session 변경사항을 저장
    session.modified = True
    
    return jsonify({'success': True, 'total_score': total_score, 'passed': total_score >= 80})

@exam_bp.route('/voca/level/<int:level_id>/result')
@login_required
def voca_exam_result(level_id):
    """VOCA 시험 결과 페이지"""
    # 레벨 정보 가져오기
    level = Level.query.filter(
        Level.id == level_id,
        Level.deleted_at.is_(None),
    ).first_or_404()
    
    # 세션에서 결과 가져오기
    results_key = f'exam_voca_results_{level_id}'
    results = session.get(results_key)
    if not results:
        # 결과를 본 뒤 뒤로 가기·새로고침으로 다시 온 경우: 저장된 마지막 점수만 보여 준다
        saved = exam_results(current_user.id, level_id).get(level_id)
        if not saved:
            flash('시험 결과를 찾을 수 없습니다.', 'danger')
            return redirect(url_for('voca.index'))
        return render_template('voca_exam/exam_result.html', level=level,
                               lesson=level_info(level), overall_score=saved['score'],
                               total_words=0, passed_words=0, is_passed=saved['passed'], rows=[])
    
    # 총점 및 합격 여부 계산
    total_words = len(results)
    passed_words = sum(1 for r in results.values() if r.get('passed', False))
    overall_score = sum(r.get('total_score', 0) for r in results.values()) // total_words
    
    # 100% 정답이면 합격, 그렇지 않으면 불합격
    is_passed = passed_words == total_words

    korea_tz = pytz.timezone('Asia/Seoul')
    korea_time = datetime.now(korea_tz)
    
    # 데이터베이스에 결과 저장
    certification = Certification(
        user_id=current_user.id,
        level_id=level_id,
        passed=is_passed,
        score=overall_score,
        exam_date=korea_time,
    )
    
    db.session.add(certification)
    db.session.commit()
    
    # 단어별 점수: 시험을 본 순서로 번호를 붙이고, 다시 볼 단어부터 보여 준다
    session_key = f'exam_voca_level_{level_id}'
    order = {str(key): place for place, key in enumerate(session.get(session_key, []), start=1)}
    words = {
        str(word.id): word
        for word in Vocabulary.query.filter(Vocabulary.id.in_([int(key) for key in results]))
    }
    rows = [
        {'number': order.get(key, place), 'word': words[key], **result}
        for place, (key, result) in enumerate(results.items(), start=1) if key in words
    ]
    rows.sort(key=lambda row: (row['passed'], row['number']))

    # 세션에서 시험 데이터 삭제
    del session[results_key]
    session.pop(session_key, None)
    
    return render_template('voca_exam/exam_result.html',
                          level=level,
                          lesson=level_info(level),
                          overall_score=overall_score,
                          total_words=total_words,
                          passed_words=passed_words,
                          is_passed=is_passed,
                          rows=rows)
