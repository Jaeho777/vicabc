"""Device-independent pronunciations are verified assets, not an inference API."""
import hashlib
import json
import re
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from app.services.voca_audio import MANIFEST, voca_audio_path, voca_preview_path, voca_audio_credit


class CommonVocaAudioTests(TestCase):
    def test_every_asset_has_a_valid_hash_duration_and_non_silent_signal(self):
        manifest=json.loads(MANIFEST.read_text())
        self.assertEqual(manifest["voice"],"human-recordings")
        self.assertEqual(len(manifest["words"]),800)
        static=Path(__file__).resolve().parents[1]/"app/static"
        for record in [*manifest["words"].values(),manifest["preview"]]:
            self.assertTrue(record["path"].startswith(("audio/voca/recorded-v2/", "audio/voca/recorded-cc0-v1/")))
            self.assertIn('recording', record)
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

    def test_preview_uses_a_real_hello_recording_instead_of_the_old_synthetic_clip(self):
        self.assertTrue(voca_preview_path().endswith(".mp3"))
        self.assertNotEqual(voca_preview_path(),voca_audio_path("class"))
        self.assertEqual(voca_preview_path(), voca_audio_path('hello'))

    def test_class_and_school_use_pinned_cc0_recordings_not_synthesized_candidates(self):
        manifest = json.loads(MANIFEST.read_text())
        for word in ('class', 'school'):
            record = manifest['words'][word]
            self.assertTrue(record['path'].startswith('audio/voca/recorded-cc0-v1/'))
            self.assertEqual(record['recording']['license'], 'CC0-1.0')
            self.assertEqual(record['recording']['creator'], 'Grendelkhan')
            self.assertEqual(len(record['recording']['source_sha256']), 64)
            self.assertIn(word + '.wav', record['recording']['source_url'])
            self.assertIsNotNone(voca_audio_credit(word))

    def test_recording_credit_is_not_generated_for_unknown_or_synthetic_words(self):
        self.assertIsNone(voca_audio_credit('unknown-word-for-test'))
        with patch('app.services.voca_audio.audio_manifest', return_value={'words': {'synthetic': {'path': 'old.mp3'}}}):
            self.assertIsNone(voca_audio_credit('synthetic'))

    def test_recording_credit_rejects_untrusted_link_schemes(self):
        with patch('app.services.voca_audio.audio_manifest', return_value={
            'words': {'class': {'recording': {
                'license': 'CC0-1.0', 'license_url': 'https://creativecommons.org/publicdomain/zero/1.0/',
                'source_url': 'javascript:alert(1)',
            }}}
        }):
            self.assertIsNone(voca_audio_credit('class'))

    def test_public_catalog_contains_the_exact_complete_word_to_audio_mapping(self):
        root = MANIFEST.parents[2]
        html = (root / 'app/static/audio/voca/recorded-v2/credits.html').read_text()
        match = re.search(r'const recordings = (\[.*?\]);\nconst size', html, re.S)
        self.assertIsNotNone(match)
        catalog = json.loads(match.group(1))
        manifest = json.loads(MANIFEST.read_text())
        self.assertEqual(len(catalog), len(manifest['words']))
        self.assertEqual({row['word'] for row in catalog}, set(manifest['words']))
        for row in catalog:
            self.assertEqual(row['path'], '/static/' + manifest['words'][row['word']]['path'])
            self.assertEqual(row['source_url'], manifest['words'][row['word']]['recording']['source_url'])

    def test_every_word_has_an_exact_pinned_source_and_valid_license_credit(self):
        root = MANIFEST.parents[2]
        manifest = json.loads(MANIFEST.read_text())
        sources = json.loads((root / 'app/data/voca_recorded_sources.json').read_text())['words']
        self.assertEqual(set(manifest['words']), set(sources))
        for word, record in manifest['words'].items():
            self.assertEqual(sources[word]['word'], word)
            self.assertEqual(record['recording']['source_sha256'], sources[word]['source_sha256'])
            credit = voca_audio_credit(word)
            self.assertIsNotNone(credit, word)
            self.assertTrue(credit['creator'])
            self.assertTrue(credit['license_label'])

    def test_recording_credit_rejects_a_substituted_license_link(self):
        with patch('app.services.voca_audio.audio_manifest', return_value={
            'words': {'class': {'recording': {
                'license': 'CC0-1.0', 'license_url': 'https://untrusted.invalid/',
                'source_url': 'https://commons.wikimedia.org/wiki/File:Example.wav',
            }}}
        }):
            self.assertIsNone(voca_audio_credit('class'))
