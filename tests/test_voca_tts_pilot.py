"""The listening pilot is a separate, read-only static page, not a rollout."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('tts_pilot_build', ROOT / 'scripts/build_voca_tts_pilot.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)
OUTPUT = ROOT / 'app/static/audio/voca/tts-pilot-20261214-v1'


class VocaTTSPilotTests(TestCase):
    def setUp(self):
        self.pilot = json.loads((OUTPUT / 'pilot.json').read_text())
        self.active_path = ROOT / 'app/data/archive/voca_audio_recorded_20261214.json'
        self.active = json.loads(self.active_path.read_text())

    def test_rejected_pilot_retains_its_original_human_recording_reference(self):
        self.assertEqual(self.pilot['status'], 'listening-review-only')
        self.assertFalse(self.pilot['active_learning_audio_changed'])
        self.assertEqual(hashlib.sha256(self.active_path.read_bytes()).hexdigest(), self.pilot['active_manifest_sha256'])
        self.assertEqual(self.active['voice'], 'human-recordings')
        self.assertEqual(len(self.active['words']), 800)

    def test_exactly_twenty_curriculum_words_have_both_fixed_voices(self):
        self.assertEqual(len(self.pilot['words']), 20)
        self.assertEqual({row['word'] for row in self.pilot['words']}, set(builder.WORDS))
        self.assertEqual(self.pilot['voices'], list(builder.VOICES))
        for row in self.pilot['words']:
            self.assertEqual(set(row['samples']), {'Aiden', 'Ryan'})
            self.assertEqual(row['current'], '/static/' + self.active['words'][row['word']]['path'])

    def test_all_forty_mp3s_are_present_hash_pinned_and_level_checked(self):
        for row in self.pilot['words']:
            for sample in row['samples'].values():
                self.assertTrue(sample['path'].startswith('/static/' + builder.PREFIX + '/'))
                path = ROOT / 'app' / sample['path'].removeprefix('/')
                blob = path.read_bytes()
                self.assertEqual(hashlib.sha256(blob).hexdigest(), sample['sha256'])
                self.assertEqual(len(blob), sample['bytes'])
                self.assertGreaterEqual(sample['duration'], .3)
                self.assertLessEqual(sample['duration'], 3.3)
                self.assertLessEqual(abs(sample['lufs'] - builder.TARGET_LUFS), 1.0)
                self.assertLessEqual(sample['true_peak_db'], -.8)

    def test_preview_embeds_the_same_complete_pilot_without_device_tts(self):
        html = (OUTPUT / 'index.html').read_text()
        match = re.search(r'const pilot = (\{.*?\});\nconst audio', html, re.S)
        self.assertIsNotNone(match)
        self.assertEqual(json.loads(match.group(1)), self.pilot)
        self.assertNotIn('speechSynthesis', html)
        self.assertNotIn('SpeechSynthesisUtterance', html)
        self.assertIn('실제 학습 음원 변경 없음', html)

    def test_preview_renderer_escapes_script_closing_tags(self):
        html = builder.render_preview({'word': '</script><script>bad()</script>'})
        self.assertNotIn('"</script><script>bad()', html)
        self.assertIn('\\u003c/script', html)

    def test_model_weights_and_generation_recipe_are_recorded(self):
        self.assertEqual(self.pilot['model'], builder.MODEL_ID)
        self.assertEqual(self.pilot['revision'], builder.REVISION)
        self.assertEqual(self.pilot['generation_options'], builder.GENERATION)
        self.assertEqual(len(self.pilot['recipe_sha256']), 64)

    def test_unresolved_word_is_explicitly_marked_for_listening_review(self):
        book = next(row for row in self.pilot['words'] if row['word'] == 'book')
        self.assertEqual(book['review_note'], builder.REVIEW_NOTES['book'])
        html = (OUTPUT / 'index.html').read_text()
        self.assertIn('추가 확인 필요', html)
        self.assertIn('별도 발음 검수', html)
