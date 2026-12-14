"""Real course assessment routes with isolated storage and mocked ASR only."""

from datetime import datetime, timedelta
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import io
import json
from unittest import TestCase
from unittest.mock import patch

from app.extensions import db
from app.models.school import LearningRecord
from app.models.village_course_attempt import VillageCourseAttempt
from app.models.village_certification import VillageCertification
from app.services.school_activity import roster_learning_briefs, summary
from app.services.village_assessment import (
    AssessmentConflict, MAX_AUDIO_BYTES, save_answer, sentence_score, start_attempt,
)
import test_school as fixtures


class VillageAssessmentTests(TestCase):
    setUp = fixtures.SchoolTests.setUp
    tearDown = fixtures.SchoolTests.tearDown
    sign_in = fixtures.SchoolTests.sign_in
    post = fixtures.SchoolTests.post

    def begin(self, number=1):
        self.sign_in(self.student)
        response = self.post(f"/village/{number}/certification")
        self.assertEqual(response.status_code, 303)
        return db.session.get(VillageCourseAttempt, int(response.location.rsplit("/", 1)[1]))

    def audio(self, attempt, revision=0, transcript="Good morning, Mr. Kim!", **fields):
        with patch("app.routes.village.transcribe_audio", return_value={"text": transcript}):
            return self.client.post(
                f"/village/certification/{attempt.id}/answers",
                data={
                    "csrf_token": "school-test-csrf", "revision": str(revision),
                    "audio": (io.BytesIO(b"test-audio"), "answer.webm", "audio/webm"),
                    **fields,
                },
            )

    def test_get_does_not_create_attempt_and_start_requires_csrf(self):
        self.sign_in(self.student)
        html = self.client.get("/village/5/certification")
        self.assertEqual(html.status_code, 200)
        self.assertTrue(html.cache_control.private)
        self.assertTrue(html.cache_control.no_store)
        self.assertEqual(html.headers["X-Content-Type-Options"], "nosniff")
        self.assertIn("2학년 1과", html.get_data(as_text=True))
        self.assertEqual(VillageCourseAttempt.query.count(), 0)
        self.assertEqual(self.client.post("/village/5/certification").status_code, 400)
        self.assertEqual(self.post("/village/17/certification").status_code, 404)

    def test_home_and_navigation_open_actual_course_certification_catalog(self):
        self.sign_in(self.student)
        home = self.client.get("/").get_data(as_text=True)
        self.assertIn('/village/?mode=certification', home)
        response = self.client.get("/village/?mode=certification")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn("인증할 과를 선택하세요", html)
        for number in range(1, 17):
            self.assertIn(f'/village/{number}/certification', html)
        self.assertEqual(VillageCourseAttempt.query.count(), 0)

    def test_start_reuses_pending_attempt_and_freezes_all_actual_lessons(self):
        attempt = self.begin(5)
        first_id = attempt.id
        prompts = json.loads(attempt.prompts_json)
        self.assertEqual(len(prompts), 12)
        self.assertEqual([p["lesson"] for p in prompts], list(range(1, 13)))
        self.assertTrue(all(p["prompt"] and p["answer"] for p in prompts))
        self.assertEqual(self.begin(5).id, first_id)
        html = self.client.get(f"/village/certification/{first_id}")
        self.assertEqual(html.status_code, 200)
        self.assertEqual(html.headers["Cache-Control"], "private, no-store")

    def test_other_student_cannot_read_or_submit_attempt(self):
        attempt = self.begin()
        self.sign_in(self.other_student)
        self.assertEqual(self.client.get(f"/village/certification/{attempt.id}").status_code, 404)
        self.assertEqual(self.audio(attempt).status_code, 404)

    def test_answer_requires_csrf_and_server_question_revision(self):
        attempt = self.begin()
        self.assertEqual(self.audio(attempt, csrf_token="wrong").status_code, 400)
        self.assertEqual(self.audio(attempt, revision=-1).status_code, 409)
        self.assertEqual(self.audio(attempt, revision=99).status_code, 409)
        self.assertEqual(attempt.revision, 0)

    def test_no_audio_empty_or_unsupported_upload_rejected(self):
        attempt = self.begin()
        endpoint = f"/village/certification/{attempt.id}/answers"
        for extra in (
            {},
            {"audio": (io.BytesIO(b""), "answer.webm", "audio/webm")},
            {"audio": (io.BytesIO(b"html"), "answer.html", "text/html")},
        ):
            self.assertEqual(self.client.post(endpoint, data={
                "csrf_token": "school-test-csrf", "revision": "0", **extra,
            }).status_code, 400)

    def test_oversized_upload_is_not_transcribed(self):
        attempt = self.begin()
        with patch("app.routes.village.transcribe_audio") as recognize:
            response = self.client.post(f"/village/certification/{attempt.id}/answers", data={
                "csrf_token": "school-test-csrf", "revision": "0",
                "audio": (io.BytesIO(b"x" * (MAX_AUDIO_BYTES + 1)), "a.webm", "audio/webm"),
            })
        self.assertEqual(response.status_code, 413)
        recognize.assert_not_called()

    def test_server_marks_real_answer_and_ignores_forged_score_or_reference(self):
        attempt = self.begin()
        response = self.audio(attempt, transcript="unrelated nonsense", score="100", passed="1", reference_text="unrelated nonsense")
        self.assertEqual(response.status_code, 200)
        result = response.get_json()
        self.assertEqual(result["results"][0]["score"], 0)
        self.assertEqual(result["results"][0]["expected"], "Good morning, Mr. Kim!")
        self.assertFalse(result["passed"])

    def test_duplicate_answer_does_not_add_records_or_advance_twice(self):
        attempt = self.begin()
        self.assertEqual(self.audio(attempt).status_code, 200)
        self.assertEqual(self.audio(attempt).status_code, 409)
        db.session.refresh(attempt)
        self.assertEqual(attempt.revision, 1)
        self.assertEqual(LearningRecord.query.filter_by(user_id=self.student.id, action="assessed").count(), 1)

    def test_asr_failure_keeps_question_retryable(self):
        attempt = self.begin()
        with patch("app.routes.village.transcribe_audio", side_effect=RuntimeError("test failure")):
            response = self.client.post(f"/village/certification/{attempt.id}/answers", data={
                "csrf_token": "school-test-csrf", "revision": "0",
                "audio": (io.BytesIO(b"bad-audio"), "a.webm", "audio/webm"),
            })
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("test failure", response.get_data(as_text=True))
        db.session.refresh(attempt)
        self.assertEqual(attempt.revision, 0)
        self.assertEqual(self.audio(attempt).status_code, 200)

    def test_completed_course_certifies_exact_course_in_detail_and_roster(self):
        attempt = self.begin()
        db.session.add(VillageCertification(user_id=self.student.id, level_label="A2", passed=True, score=88))
        db.session.commit()
        for revision, prompt in enumerate(json.loads(attempt.prompts_json)):
            response = self.audio(attempt, revision, prompt["answer"])
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.get_json()["completed"], revision == 11)
        db.session.refresh(attempt)
        self.assertTrue(attempt.passed)
        self.assertEqual(attempt.score, 100)
        detail = summary(self.student)["learning_map"]["areas"][1]
        roster = roster_learning_briefs([self.student])[self.student.id]["report"]["areas"][1]
        self.assertEqual(detail["certification_label"], "1학년 1과")
        self.assertEqual(detail["stages"][0]["state"], "certified")
        self.assertEqual([s["state"] for s in detail["stages"]].count("certified"), 1)
        self.assertEqual(roster["certification_label"], detail["certification_label"])
        self.assertEqual(VillageCertification.query.count(), 1)
        self.assertEqual(self.audio(attempt, 12).status_code, 409)

    def test_failed_course_is_not_certified_and_can_be_retried(self):
        attempt = self.begin()
        for revision in range(12):
            self.assertEqual(self.audio(attempt, revision, "").status_code, 200)
        db.session.refresh(attempt)
        self.assertTrue(attempt.completed)
        self.assertFalse(attempt.passed)
        area = summary(self.student)["learning_map"]["areas"][1]
        # Unified display name does not change an actual failed assessment.
        self.assertEqual(area["stages"][0]["state"], "viewed")
        self.assertEqual(area["stages"][0]["state_label"], "인증완료")
        self.assertFalse(attempt.passed)
        self.assertNotEqual(self.begin().id, attempt.id)

    def test_expired_attempt_cannot_submit_and_start_creates_new(self):
        attempt = self.begin()
        attempt.started_at = datetime.utcnow() - timedelta(days=2)
        db.session.commit()
        self.assertEqual(self.audio(attempt).status_code, 409)
        self.assertNotEqual(self.begin().id, attempt.id)

    def test_transaction_rollback_preserves_original_revision(self):
        attempt = self.begin()
        save_answer(attempt, 0, "Good morning, Mr. Kim!")
        db.session.rollback()
        self.assertEqual(db.session.get(VillageCourseAttempt, attempt.id).revision, 0)
        self.assertEqual(LearningRecord.query.filter_by(action="assessed").count(), 0)

    def test_scoring_is_bounded_and_repetition_cannot_inflate_it(self):
        self.assertEqual(sentence_score("Good morning!", "good morning."), 100)
        self.assertEqual(sentence_score("", "Good morning"), 0)
        self.assertLess(sentence_score("good " * 100, "good morning"), 5)
        self.assertEqual(sentence_score("I'm Tom.", "I’m Tom!"), 100)

    def test_pass_boundary_uses_all_twelve_answers_and_seventy_five(self):
        for score, expected_pass in ((74.9, False), (75.0, True)):
            attempt = self.begin()
            with patch("app.services.village_assessment.sentence_score", return_value=score):
                for revision in range(12):
                    result = save_answer(attempt, revision, "recorded answer")
            db.session.commit()
            self.assertEqual(result["score"], score)
            self.assertEqual(result["passed"], expected_pass)

    def test_snapshot_is_used_after_content_changes(self):
        attempt = self.begin()
        with patch("app.services.village_assessment.get_village", return_value=None):
            result = save_answer(attempt, 0, "Good morning, Mr. Kim!")
        self.assertEqual(result["results"][0]["score"], 100)

    def test_all_sixteen_courses_have_actual_assessment_content(self):
        self.sign_in(self.student)
        for number in range(1, 17):
            attempt = start_attempt(self.student.id, number)
            self.assertEqual(len(json.loads(attempt.prompts_json)), 12)
        db.session.rollback()

    def test_mysql_parallel_answers_advance_only_once(self):
        if db.engine.dialect.name != "mysql":
            self.skipTest("Requires the guarded isolated MySQL test database")
        attempt_id = self.begin().id
        # Close the parent session's snapshot before concurrent workers commit.
        db.session.remove()
        barrier = Barrier(2)

        def answer(_):
            with self.app.app_context():
                attempt = db.session.get(VillageCourseAttempt, attempt_id)
                barrier.wait(timeout=10)
                try:
                    save_answer(attempt, 0, "Good morning, Mr. Kim!")
                    db.session.commit()
                    return True
                except AssessmentConflict:
                    db.session.rollback()
                    return False
                finally:
                    db.session.remove()

        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(answer, [1, 2])), [False, True])
        self.assertEqual(db.session.get(VillageCourseAttempt, attempt_id).revision, 1)
        self.assertEqual(LearningRecord.query.filter_by(action="assessed").count(), 1)
