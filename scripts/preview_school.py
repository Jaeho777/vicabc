"""Local-only UI sandbox. Never connects to the configured production database.

Run: .venv/bin/python scripts/preview_school.py
All users, phone numbers, learning results and church names here are synthetic.
The role switch exists only on this standalone loopback app, never in create_app.
"""

import argparse
from datetime import datetime, timedelta
import json
import os
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
# Another checkout's app/ can be shown with the same demo data, to compare UIs.
# Optional, git-ignored: the real Story sentences with their Korean translations.
LESSONS = ROOT / "outputs/story-lessons.json"
APP_ROOT = Path(os.environ.get("VICABC_PREVIEW_APP_ROOT") or ROOT).resolve()
sys.path[:0] = [str(APP_ROOT), str(Path(__file__).resolve().parent)]

from flask import (
    abort,
    redirect,
    render_template,
    send_from_directory,
    session,
    url_for,
)
from flask_login import login_user, logout_user

from app import create_app
from app.extensions import db
from app.models import Chapter, Level, Story, User, Vocabulary
from app.models.school import LearningRecord, LoginRecord
from app.models.certification import Certification
from app.models.story_certification import StoryCertification
from app.models.story_progress import StoryProgress
from app.models.user_progress import UserProgress
from app.models.village_certification import VillageCertification
from app.models.village_progress import VillageProgress
from app.services.school_accounts import add_account, create_organization
from app.services.school_activity import assign_scope, catalog, preserve_completion
from app.services.dashboard import ensure_dashboard_notices
from app.services.vocabulary_seed import sync_packaged_vocabulary
import preview_speech


def demo_user(username, name, admin=False):
    account = User(
        username=username,
        full_name=name,
        is_admin=admin,
        admin_type="A" if admin else None,
        gender="미입력",
        age=0,
        church="미배정",
        grade=0,
        parent_phone="",
        security_question="로컬 시연",
        security_answer="사용 안 함",
    )
    account.set_password("LocalDemo123!")
    db.session.add(account)
    db.session.flush()
    return account


def story_recordings(grade, chapter):
    """Real packaged recordings; they do not match the synthetic sentences."""
    root = APP_ROOT / "app/static/audio/stories"
    files = (root / f"{grade}/{grade}-{chapter}").glob("*.m*")
    return [str(path.relative_to(root)) for path in sorted(
        files, key=lambda path: [int(part) for part in re.findall(r"\d+", path.stem)]
    )]


def use_story_lessons(path):
    """Replace the synthetic Story text. Row ids stay, so demo progress still fits."""
    lessons = json.loads(path.read_text())
    if lessons.get("version") != 1:
        raise ValueError("Unsupported Story lessons file")
    for lesson in lessons["chapters"]:
        chapter = Chapter.query.filter_by(grade=lesson["grade"], order=lesson["order"]).one()
        stories = Story.query.filter_by(chapter_id=chapter.id).order_by(Story.order).all()
        if [story.order for story in stories] != [item["order"] for item in lesson["sentences"]]:
            raise ValueError(f"Sentence count differs: {lesson['grade']}-{lesson['order']}")
        chapter.title = lesson["title"]
        for story, item in zip(stories, lesson["sentences"]):
            story.english_text, story.korean_text = item["english"], item["korean"]
            story.audio_filename = item["audio"]
    db.session.commit()


def create_preview(database, session_cookie="vicabc-preview", lessons=None):
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "local-preview-only-not-for-production-20261109",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///" + str(database),
            "SESSION_COOKIE_SECURE": False,
            # Cookies ignore ports, so each preview needs its own login cookie.
            "SESSION_COOKIE_NAME": session_cookie,
            "NOTICE_UPLOAD_DIR": str(database.parent / "notices"),
            "NOTICE_PREVIEW_DIR": str(database.parent / "notice-previews"),
            "SCHOOL_ACTIVITY_STARTED_AT": None,
        }
    )
    app.config["TEMPLATES_AUTO_RELOAD"] = True
    app.jinja_env.auto_reload = True
    preview_speech.install(app)
    with app.app_context():
        assert (
            db.engine.url.drivername == "sqlite"
            and Path(db.engine.url.database) == database
        )
        db.create_all()
        sync_packaged_vocabulary()
        ensure_dashboard_notices()
        # Match the read-only production inventory's structure, not its users or
        # learning results. Bible is 6 grades / 71 chapters / 738 sentences.
        bible_sentence_counts = {
            1: [10, 10, 10, 9, 10, 10, 10, 11, 10, 11],
            2: [11, 10, 10, 10, 11, 10, 11, 11, 11, 10, 10, 10],
            3: [10, 10, 10, 11, 10, 10, 10, 10, 11, 10, 10, 10],
            4: [10, 10, 11, 11, 10, 14, 10, 10, 10, 11, 9, 10],
            5: [10, 11, 10, 10, 11, 10, 11, 10, 10, 11, 10, 12],
            6: [11, 11, 10, 11, 11, 11, 11, 11, 10, 10, 10, 11, 10],
        }
        for grade, counts in bible_sentence_counts.items():
            for number, count in enumerate(counts, start=1):
                chapter = Chapter(
                    grade=grade,
                    semester=1,
                    order=number,
                    title=f"{grade}학년 성경 이야기 {number}",
                    category="초등",
                )
                db.session.add(chapter)
                db.session.flush()
                recordings = story_recordings(grade, number)
                for item in range(1, count + 1):
                    db.session.add(
                        Story(
                            chapter_id=chapter.id,
                            order=item,
                            english_text=f"Demo Bible sentence {grade}.{number}.{item}.",
                            korean_text=f"예시 문장 {grade}.{number}.{item}",
                            # Exams only start when every sentence has a recording.
                            audio_filename=recordings[(item - 1) % len(recordings)],
                        )
                    )
        # Production still has 40 courses of the previous curriculum: exams only.
        for number, place in ((1, "학교"), (2, "가족")):
            older = Level(name=f"초등{number}-G{number}-{place}", category="초등")
            db.session.add(older)
            db.session.flush()
            for word, meaning in (("school", "학교"), ("family", "가족"), ("book", "책")):
                db.session.add(
                    Vocabulary(word=word, meaning=meaning, part_of_speech="명", level_id=older.id)
                )
        admin = demo_user("demo-admin", "전체 관리자", True)
        demo_user("demo-new-owner", "서정우")
        waiting_student = demo_user("registered-student", "박서연")
        waiting_student.grade, waiting_student.education_level = 2, "초등"
        waiting_student.phone, waiting_student.parent_phone = (
            "01000000004",
            "01000009004",
        )
        demo_user("registered-teacher", "홍서준")
        owners = [
            demo_user(f"demo-owner-{i}", name)
            for i, name in enumerate(["이정민", "최지훈"], start=1)
        ]
        churches = [
            create_organization(admin, name, "group", plan, owner)
            for name, plan, owner in zip(
                ["인천온누리교회", "포항장성교회"], ["class2", "class1"], owners
            )
        ]
        teacher = add_account(
            owners[0],
            churches[0].id,
            "demo-teacher",
            "김민지",
            "LocalDemo123!",
            "teacher",
        )
        teacher2 = add_account(
            owners[0],
            churches[0].id,
            "demo-teacher-two",
            "최준호",
            "LocalDemo123!",
            "teacher",
        )
        student = add_account(
            teacher,
            churches[0].id,
            "demo-student",
            "김하늘",
            "2468",
            "student",
            grade="초등:2",
            phone="01000000001",
        )
        novice = add_account(
            teacher,
            churches[0].id,
            "demo-new-student",
            "이새봄",
            "2468",
            "student",
            grade="초등:2",
            phone="01000000002",
        )
        add_account(
            teacher2,
            churches[0].id,
            "demo-other-student",
            "정도윤",
            "2468",
            "student",
            grade="초등:4",
            phone="01000000003",
        )
        db.session.flush()
        student.parent_phone, novice.parent_phone = "01000009001", "01000009002"
        entries = catalog()
        assign_scope(student, entries)
        assign_scope(novice, entries)
        now = datetime.utcnow()
        voca_level = next(
            e["stage_key"]
            for e in entries
            if e["domain"] == "voca" and e["stage"].startswith("Village 5 ")
        )
        bible_chapter = next(
            e["stage_key"]
            for e in entries
            if e["domain"] == "story" and e["grade"] == 2
        )
        db.session.add_all(
            [
                Certification(
                    user_id=student.id,
                    level_id=int(voca_level.split(":")[1]),
                    passed=True,
                    score=92,
                ),
                StoryCertification(
                    user_id=student.id,
                    chapter_id=int(bible_chapter.split(":")[1]),
                    passed=True,
                    score=90,
                ),
                VillageCertification(
                    user_id=student.id, level_label="A2", passed=True, score=88
                ),
            ]
        )
        for account in (student, teacher, owners[0], admin):
            db.session.add(
                LoginRecord(
                    user_id=account.id,
                    logged_in_at=now - timedelta(hours=16, minutes=24),
                )
            )
        # Saved results are fixture data, not claims about real students.
        for domain, finished, partial in (
            ("voca", 5, 15),
            ("village", 5, 3),
            ("story", 2, 4),
        ):
            groups = {}
            for entry in entries:
                if entry["domain"] == domain and (
                    domain != "story" or entry.get("grade") == 2
                ):
                    groups.setdefault(entry["stage_key"], []).append(entry)
            for stage_number, items in enumerate(groups.values(), start=1):
                subset = (
                    items
                    if stage_number <= finished
                    else items[:partial] if stage_number == finished + 1 else []
                )
                for i, entry in enumerate(subset):
                    completed = domain != "village"
                    db.session.add(
                        LearningRecord(
                            user_id=student.id,
                            domain=domain,
                            content_key=entry["key"],
                            stage=entry["stage"],
                            item_number=entry["number"],
                            action="submitted" if completed else "viewed",
                            score=88 if completed else None,
                            completed=completed,
                            recorded_at=now
                            - timedelta(
                                hours=17, minutes=100 - stage_number, seconds=50 - i
                            ),
                        )
                    )
                    if completed:
                        preserve_completion(student.id, domain, entry["key"])
                        # Real saving writes a progress row next to each record.
                        model, column = (
                            (UserProgress, "vocabulary_id")
                            if domain == "voca"
                            else (StoryProgress, "story_id")
                        )
                        db.session.add(model(**{
                            "user_id": student.id, column: int(entry["key"]),
                            "status": 2, "speaking_score": 88,
                            "english_writing_score": 88, "korean_writing_score": 88,
                            "total_score": 88, "study_count": 1,
                            "last_studied_at": now - timedelta(
                                hours=17, minutes=100 - stage_number, seconds=50 - i
                            ),
                        }))
        # A grade-2 student also studies a grade-3 course. Lookup does not promote
        # the student, and no synthetic history is ever written to production.
        for entry in entries:
            if entry["domain"] == "village" and entry["key"] in ("9:1", "9:2", "9:3"):
                db.session.add(LearningRecord(
                    user_id=student.id, domain="village", content_key=entry["key"],
                    stage=entry["stage"], item_number=entry["number"], action="viewed",
                    completed=False, recorded_at=now-timedelta(minutes=5-entry["number"]),
                ))
        db.session.add(VillageProgress(
            user_id=student.id, village_number=9, lesson_number=3, study_count=1,
            last_studied_at=now - timedelta(minutes=2),
        ))
        db.session.commit()
        # Synthetic passed-course fixture uses the same server marking/ledger
        # as production, without a microphone or a real student's records.
        from app.services.village_assessment import start_attempt, save_answer

        certified = demo_user("demo-course-student", "박지우")
        certified.grade, certified.education_level = 2, "초등"
        assign_scope(certified)
        ungraded = demo_user("demo-ungraded-student", "오민준")
        assign_scope(ungraded)
        attempt = start_attempt(certified.id, 5)
        for revision, prompt in enumerate(json.loads(attempt.prompts_json)):
            save_answer(attempt, revision, prompt["answer"])
        db.session.commit()
        roles = {
            "admin": admin.id,
            "master": owners[0].id,
            "teacher": teacher.id,
            "student": student.id,
            "new-student": novice.id,
            "certified-student": certified.id,
            "ungraded-student": ungraded.id,
        }
        app.config["PREVIEW_ROLES"] = roles
        if lessons:
            use_story_lessons(lessons)

    @app.get("/__preview__/<name>")
    def preview_role(name):
        if name.removeprefix("speech-") in preview_speech.MODES:
            app.config["PREVIEW_SPEECH_MODE"] = name.removeprefix("speech-")
            return redirect(url_for("preview_index"))
        home = name == "student-home"
        if home:
            name = "student"
        if name not in roles:
            abort(404)
        logout_user()
        session.clear()
        login_user(db.session.get(User, roles[name]), fresh=True)
        return redirect(
            url_for(
                "main.index"
                if home
                else (
                    "auth.profile"
                    if name in ("student", "new-student", "certified-student", "ungraded-student")
                    else "school.dashboard"
                )
            )
        )

    @app.get("/__preview__/")
    def preview_index():
        return render_template(
            "school/preview_index.html",
            roles=(
                ("student-home", "학생 · 홈 화면"),
                ("student", "학생 · 학년별 과정 박스"),
                ("new-student", "신규 학생 · 학습 전"),
                ("certified-student", "학생 · Village 과별 인증 완료"),
                ("ungraded-student", "학생 · 학년 미등록 조회"),
                ("teacher", "교사 · 담당 학생 등록"),
                ("master", "교회 관리자 · 교사와 학생"),
                ("admin", "전체 관리자 · 교회 목록"),
                *(
                    (
                        f"speech-{mode}",
                        f"말하기 채점 · {label}"
                        + (" ✓ 선택됨" if app.config["PREVIEW_SPEECH_MODE"] == mode else ""),
                    )
                    for mode, label in preview_speech.MODES.items()
                ),
            ),
        )

    @app.get("/__preview__/captures/", defaults={"filename": "index.html"})
    @app.get("/__preview__/captures/<path:filename>")
    def preview_captures(filename):
        return send_from_directory(
            ROOT.parent / "outputs" / "school-review-20261207", filename
        )

    @app.after_request
    def local_preview_headers(response):
        response.headers["X-VICABC-Preview"] = "synthetic-local-only"
        return response

    return app


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8097)
    args = parser.parse_args()
    directory = Path(tempfile.mkdtemp(prefix="vicabc-local-preview-"))
    lessons = LESSONS if LESSONS.exists() else None
    app = create_preview(directory / "demo.sqlite3", f"vicabc-preview-{args.port}", lessons)
    print(f"LOCAL ONLY: http://127.0.0.1:{args.port}/__preview__/student", flush=True)
    app.run(host="127.0.0.1", port=args.port, debug=False, use_reloader=False)
