"""Offline guard tests for bounded generation; no paid API or cloud writes."""
from contextlib import redirect_stdout
import importlib.util
import io
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('google_voca_build', ROOT / 'scripts/build_google_voca_audio.py')
builder = importlib.util.module_from_spec(spec)
spec.loader.exec_module(builder)


class GoogleVocaBuildTests(TestCase):
    def test_default_is_offline_and_counts_only_new_characters(self):
        with patch.object(builder.subprocess, 'run') as auth, patch.object(builder.urllib.request, 'urlopen') as network:
            with redirect_stdout(io.StringIO()) as out:
                builder.main([])
            plan = json.loads(out.getvalue())
            self.assertEqual(plan['maximum_new_characters'], 3874)
            self.assertEqual(plan['maximum_new_requests'], 797)
            self.assertEqual(plan['automatic_retries'], 0)
            auth.assert_not_called()
            network.assert_not_called()

    def test_ledger_reserves_before_request_and_refuses_uncertain_retry(self):
        with TemporaryDirectory() as tmp:
            ledger = builder.Ledger(Path(tmp) / 'ledger.json', 'test-project', ['apple'])
            self.assertIsNone(ledger.claim('apple'))
            with self.assertRaisesRegex(ValueError, 'uncertain request'):
                ledger.claim('apple')
            state = json.loads(ledger.path.read_text())
            self.assertEqual(state['requests']['apple']['characters'], 5)
            self.assertEqual(ledger.path.stat().st_mode & 0o777, 0o600)

    def test_character_cap_and_word_allowlist_fail_closed(self):
        with TemporaryDirectory() as tmp, patch.object(builder, 'CHARACTER_LIMIT', 5):
            ledger = builder.Ledger(Path(tmp) / 'ledger.json', 'test-project', ['apple', 'banana'])
            ledger.claim('apple')
            with self.assertRaisesRegex(ValueError, 'ceiling'):
                ledger.claim('banana')
            with self.assertRaises(ValueError):
                ledger.claim('arbitrary input')
            with self.assertRaises(ValueError):
                ledger.claim('class')

    def test_reviewed_interruption_counts_both_attempts_and_cannot_loop(self):
        with TemporaryDirectory() as tmp:
            ledger = builder.Ledger(Path(tmp) / 'ledger.json', 'test-project', ['deep'])
            ledger.claim('deep')
            ledger.authorize_interrupted_recovery(['deep'])
            self.assertIsNone(ledger.claim('deep'))
            with self.assertRaises(ValueError):
                ledger.claim('deep')
            self.assertEqual(ledger.accounting()['maximum_submitted_characters'], 8)
            self.assertEqual(ledger.accounting()['maximum_submitted_requests'], 2)
            ledger.authorize_interrupted_recovery(['deep'])
            self.assertIsNone(ledger.claim('deep'))
            ledger.authorize_interrupted_recovery(['deep'])
            self.assertIsNone(ledger.claim('deep'))
            with self.assertRaises(ValueError):
                ledger.authorize_interrupted_recovery(['deep'])
            self.assertEqual(ledger.accounting()['maximum_submitted_characters'], 16)

    def test_interrupted_recovery_has_a_separate_small_cap(self):
        with TemporaryDirectory() as tmp, patch.object(builder, 'RECOVERY_CHARACTER_LIMIT', 3):
            ledger = builder.Ledger(Path(tmp) / 'ledger.json', 'test-project', ['deep'])
            ledger.claim('deep')
            with self.assertRaises(ValueError):
                ledger.authorize_interrupted_recovery(['deep'])

    def test_completed_word_is_cached_without_a_new_reservation(self):
        with TemporaryDirectory() as tmp:
            ledger = builder.Ledger(Path(tmp) / 'ledger.json', 'test-project', ['apple'])
            ledger.claim('apple')
            ledger.complete('apple', {'sha256': 'test-hash'})
            self.assertEqual(ledger.claim('apple'), {'sha256': 'test-hash'})
            self.assertEqual(len(json.loads(ledger.path.read_text())['requests']), 1)

    def test_failed_api_request_has_no_automatic_retry(self):
        with patch.object(builder.urllib.request, 'urlopen', side_effect=TimeoutError) as network:
            with self.assertRaises(TimeoutError):
                builder.synthesize('apple', 'test-project', 'not-a-token')
            self.assertEqual(network.call_count, 1)

    def test_approved_configuration_matches_the_preview(self):
        self.assertEqual(builder.VOICE, 'en-US-Neural2-F')
        self.assertEqual(builder.CONFIG, {'audioEncoding': 'MP3', 'speakingRate': .94,
                                         'pitch': 0, 'sampleRateHertz': 24000})
        preview = json.loads((ROOT / 'app/static' / builder.PREVIEW / 'preview.json').read_text())
        self.assertEqual({row['word']: row['sha256'] for row in preview['samples']}, builder.APPROVED)

    def test_immutable_asset_is_never_silently_replaced(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / 'clip.mp3'
            builder.write_immutable(path, b'first')
            builder.write_immutable(path, b'first')
            with self.assertRaises(ValueError):
                builder.write_immutable(path, b'different')
            self.assertEqual(path.read_bytes(), b'first')

    def test_catalog_serialization_prevents_script_injection(self):
        html = builder.render_catalog({'words': {'</script><script>x</script>': {'path': 'clip.mp3'}}})
        self.assertNotIn('"</script>', html)
        self.assertIn('\\u003c/script', html)
        self.assertNotIn('speechSynthesis', html)

    def test_full_builder_reuses_approved_bytes_and_does_not_activate(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            data = root / 'app/data'
            data.mkdir(parents=True)
            source = {'words': {word: {} for word in (*builder.APPROVED, 'hello', 'apple')}}
            original = json.dumps(source).encode()
            (data / 'voca_audio.json').write_bytes(original)
            preview_root = root / 'app/static' / builder.PREVIEW
            preview_root.mkdir(parents=True)
            published = ROOT / 'app/static' / builder.PREVIEW
            preview = json.loads((published / 'preview.json').read_text())
            (preview_root / 'preview.json').write_text(json.dumps(preview))
            for row in preview['samples']:
                (preview_root / row['file']).write_bytes((published / row['file']).read_bytes())
            calls = []
            def fake_sender(word, project, token):
                calls.append(word)
                return b'fake-mp3-' + word.encode()
            def fake_stats(blob):
                return {'duration': 1, 'rms': .05, 'peak': .3, 'sample_rate': 24000}
            with patch.object(builder, 'source_manifest', return_value=(source, original)):
                manifest = builder.generate(root, 'test-project', 'not-a-token', root / 'ledger.json', fake_sender, fake_stats)
                builder.generate(root, 'test-project', 'not-a-token', root / 'ledger.json', fake_sender, fake_stats)
            self.assertEqual(set(calls), {'hello', 'apple'})
            self.assertEqual(len(calls), 2)
            self.assertEqual((data / 'voca_audio.json').read_bytes(), original)
            for word, digest in builder.APPROVED.items():
                self.assertEqual(manifest['words'][word]['sha256'], digest)
                self.assertTrue(manifest['words'][word]['reused_approved_sample'])
