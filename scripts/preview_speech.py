"""Stand-in speech recognizer for the local preview. Never imported by the app.

This returns the sentence the page asked for (or a wrong/failed one, as chosen on
the preview start page) and leaves scoring, storage and page flow to the real code.
Run the preview from an environment that has Whisper and it uses the real model.
"""

import importlib.util
import json
import os
from pathlib import Path
import sys

from flask import current_app, request

MODES = {
    "good": "잘 말함 (합격 점수)",
    "poor": "틀리게 말함 (불합격 점수)",
    "error": "음성 처리 오류",
}
REAL = "진짜 음성 인식 (Whisper, 마이크에 말한 대로 채점)"
WRONG_ANSWER = "banana"
# Long enough, with keywords for all four free-talk questions, to pass.
FREE_TALK = (
    "I am happy and great today because I play soccer and study music "
    "with my family, my mom and dad, and friends"
)


def expected_text():
    """Text the current request wants the student to say."""
    form, args = request.form, request.view_args or {}
    if args.get("attempt_id"):
        from app.extensions import db
        from app.models.village_course_attempt import VillageCourseAttempt

        attempt = db.session.get(VillageCourseAttempt, args["attempt_id"])
        return json.loads(attempt.prompts_json)[attempt.revision]["answer"]
    if form.get("exam_mode") == "1":
        from app.extensions import db
        from app.models import Story

        return db.session.get(Story, form.get("story_id", type=int)).english_text
    return form.get("word") or form.get("reference_text") or FREE_TALK


class PreviewSpeechModel:
    def transcribe(self, _path, language="en"):
        mode = current_app.config["PREVIEW_SPEECH_MODE"]
        if mode == "error":
            raise RuntimeError("Preview speech error selected on the start page")
        return {"text": WRONG_ANSWER if mode == "poor" else expected_text()}


def install(app):
    from app.services import speech_service

    app.config["PREVIEW_SPEECH_MODE"] = "good"
    load_whisper = speech_service.get_whisper_model
    if importlib.util.find_spec("whisper"):
        MODES["real"] = REAL
        app.config["PREVIEW_SPEECH_MODE"] = "real"
        # Whisper runs "ffmpeg"; this environment may bring its own copy.
        os.environ["PATH"] = os.pathsep.join([str(Path(sys.prefix) / "bin"), os.environ["PATH"]])

    def get_model(*args, **kwargs):
        real = current_app.config["PREVIEW_SPEECH_MODE"] == "real"
        return load_whisper(*args, **kwargs) if real else PreviewSpeechModel()

    speech_service.get_whisper_model = get_model
