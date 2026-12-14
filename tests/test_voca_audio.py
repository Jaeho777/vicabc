"""Device-independent pronunciations are verified assets, not an inference API."""
import hashlib
import json
from pathlib import Path
from unittest import TestCase

from app.services.voca_audio import MANIFEST, voca_audio_path, voca_preview_path


class CommonVocaAudioTests(TestCase):
    def test_every_asset_has_a_valid_hash_duration_and_non_silent_signal(self):
        manifest=json.loads(MANIFEST.read_text())
        self.assertEqual(manifest["voice"],"af_heart")
        self.assertEqual(len(manifest["words"]),800)
        static=Path(__file__).resolve().parents[1]/"app/static"
        for record in [*manifest["words"].values(),manifest["preview"]]:
            self.assertTrue(record["path"].startswith("audio/voca/kokoro-heart-v1/"))
            blob=(static/record["path"]).read_bytes()
            self.assertEqual(hashlib.sha256(blob).hexdigest(),record["sha256"])
            self.assertEqual(len(blob),record["bytes"])
            self.assertGreater(record["duration"],0.15)
            self.assertGreater(record["rms"],0.002)

    def test_case_and_whitespace_variants_share_a_pronunciation(self):
        self.assertEqual(voca_audio_path("  CLASS "),voca_audio_path("class"))
        self.assertIsNotNone(voca_audio_path("class"))

    def test_unknown_words_do_not_return_an_unrelated_audio_file(self):
        self.assertIsNone(voca_audio_path("unknown-lesson-word-98765"))

    def test_preview_is_a_separate_file_not_a_learning_word(self):
        self.assertTrue(voca_preview_path().endswith(".mp3"))
        self.assertNotEqual(voca_preview_path(),voca_audio_path("class"))
