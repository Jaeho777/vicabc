"""Offline tests: never contact Google or generate billable speech."""
from contextlib import redirect_stdout
import importlib.util
import hashlib
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('google_preview', ROOT / 'scripts/build_google_tts_preview.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class GoogleTTSPreviewTests(TestCase):
    def test_packaged_samples_are_complete_and_hash_checked(self):
        output = ROOT / 'app/static' / builder.PREFIX
        preview = json.loads((output / 'preview.json').read_text())
        self.assertEqual(preview['voice'], builder.VOICE)
        self.assertEqual([s['word'] for s in preview['samples']], list(builder.WORDS))
        self.assertEqual(preview['total_input_characters'], 15)
        self.assertFalse(preview['active_learning_audio_changed'])
        for sample in preview['samples']:
            blob = (output / sample['file']).read_bytes()
            self.assertEqual(hashlib.sha256(blob).hexdigest(), sample['sha256'])
            self.assertEqual(len(blob), sample['bytes'])
        self.assertEqual((output / 'index.html').read_text(), builder.render_preview(preview))

    def test_default_is_offline_and_exactly_fifteen_characters(self):
        with patch.object(builder.subprocess, 'run') as auth, patch.object(builder.urllib.request, 'urlopen') as api:
            with redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(builder.main([]), 0)
            self.assertEqual(json.loads(stdout.getvalue())['total_input_characters'], 15)
            auth.assert_not_called()
            api.assert_not_called()

    def test_fixed_voice_clean_text_no_ssml_and_no_extra_word(self):
        for word in builder.WORDS:
            body = builder.request_body(word)
            self.assertEqual(body['input'], {'text': word})
            self.assertEqual(body['voice']['name'], 'en-US-Neural2-F')
            self.assertEqual(body['audioConfig']['speakingRate'], .94)
        with self.assertRaises(ValueError):
            builder.request_body(' school')
        with self.assertRaises(ValueError):
            builder.request_body('apple')

    def test_reservation_survives_failure_and_blocks_duplicate(self):
        with TemporaryDirectory() as tmp:
            ledger = Path(tmp) / 'ledger.json'
            builder.reserve(ledger, 'preview-project', 'class')
            with self.assertRaises(ValueError):
                builder.reserve(ledger, 'preview-project', 'class')
            with self.assertRaises(ValueError):
                builder.reserve(ledger, 'different-project', 'school')
            for word in ('school', 'book'):
                builder.reserve(ledger, 'preview-project', word)
            self.assertEqual(json.loads(ledger.read_text())['reserved'], list(builder.WORDS))
            self.assertEqual(ledger.stat().st_mode & 0o777, 0o600)

    def test_render_escapes_script_and_does_not_use_device_voice(self):
        html = builder.render_preview({'samples': [], 'test': '</script>'})
        self.assertIn('\\u003c/script', html)
        self.assertNotIn('speechSynthesis', html)
        self.assertIn('전체 800단어의 학습 음원은 아직 교체하지 않았습니다', html)

    def test_build_uses_three_requests_preserves_manifest_and_blocks_rerun(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'app/data'
            data.mkdir(parents=True)
            manifest = data / 'voca_audio.json'
            before = json.dumps({'words': {word: {} for word in builder.WORDS}}).encode()
            manifest.write_bytes(before)
            calls = []
            def fake_sender(word, project, token):
                calls.append(word)
                return b'ID3' + word.encode() * 200
            preview = builder.build('preview-project', 'test-token', root / 'ledger.json', root, fake_sender)
            self.assertEqual(calls, list(builder.WORDS))
            self.assertEqual(manifest.read_bytes(), before)
            self.assertEqual(len(preview['samples']), 3)
            self.assertNotIn('test-token', json.dumps(preview))
            with self.assertRaises(ValueError):
                builder.build('preview-project', 'test-token', root / 'ledger.json', root, fake_sender)
            self.assertEqual(len(calls), 3)

    def test_failed_request_does_not_retry(self):
        with patch.object(builder.urllib.request, 'urlopen', side_effect=TimeoutError) as request:
            with self.assertRaises(TimeoutError):
                builder.synthesize('school', 'preview-project', 'not-a-real-token')
            self.assertEqual(request.call_count, 1)
