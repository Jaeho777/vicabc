"""Device-independent Google pronunciations and preserved licensed rollback."""
import hashlib
import json
import re
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from app.services.voca_audio import (
    MANIFEST, voca_audio_path, voca_preview_path, voca_audio_credit, voca_playback_rate,
)

ROOT = Path(__file__).resolve().parents[1]
ARCHIVE = ROOT / 'app/data/archive/voca_audio_recorded_20261214.json'


class CommonVocaAudioTests(TestCase):
    def test_every_google_asset_has_verified_content_and_valid_signal(self):
        manifest = json.loads(MANIFEST.read_text())
        self.assertEqual(manifest['voice'], 'en-US-Neural2-F')
        self.assertEqual(manifest['provider'], 'google-cloud-text-to-speech')
        self.assertEqual(manifest['audio_config']['speakingRate'], .94)
        self.assertEqual(manifest['playback_rate'], 1)
        self.assertEqual(len(manifest['words']), 800)
        for word, record in manifest['words'].items():
            self.assertEqual(record['input_text'], word)
            self.assertTrue(record['path'].startswith('audio/voca/google-neural2-v1/'))
            blob = (ROOT / 'app/static' / record['path']).read_bytes()
            self.assertEqual(hashlib.sha256(blob).hexdigest(), record['sha256'])
            self.assertEqual(len(blob), record['bytes'])
            self.assertGreater(record['duration'], .15)
            self.assertLessEqual(record['duration'], 5)
            self.assertGreater(record['rms'], .002)
            self.assertEqual(record['sample_rate'], 24000)
            self.assertNotIn('recording', record)

    def test_every_production_curriculum_word_is_covered(self):
        manifest = json.loads(MANIFEST.read_text())
        curriculum = json.loads((ROOT / 'app/data/vocabulary.json').read_text())
        words = {item['word'].strip().casefold() for level in curriculum['levels'] for item in level['words']}
        self.assertTrue(words.issubset(manifest['words']))
        self.assertEqual(set(manifest['words']), set(json.loads(ARCHIVE.read_text())['words']))

    def test_case_whitespace_and_unknown_words_are_handled_safely(self):
        self.assertEqual(voca_audio_path('  CLASS '), voca_audio_path('class'))
        self.assertIsNotNone(voca_audio_path('class'))
        self.assertIsNone(voca_audio_path('unknown-lesson-word-98765'))
        self.assertIsNone(voca_audio_path(None))

    def test_preview_uses_the_same_google_hello_clip(self):
        self.assertEqual(voca_preview_path(), voca_audio_path('hello'))
        self.assertEqual(voca_playback_rate(), 1)

    def test_approved_three_samples_are_reused_exactly(self):
        preview = json.loads((ROOT / 'app/static/audio/voca/google-neural2-preview-20261215-v1/preview.json').read_text())
        manifest = json.loads(MANIFEST.read_text())
        for sample in preview['samples']:
            record = manifest['words'][sample['word']]
            self.assertEqual(record['sha256'], sample['sha256'])
            self.assertTrue(record['reused_approved_sample'])

    def test_public_google_catalog_matches_the_active_manifest(self):
        output = ROOT / 'app/static/audio/voca/google-neural2-v1'
        manifest = json.loads(MANIFEST.read_text())
        self.assertEqual(json.loads((output / 'catalog.json').read_text()), manifest)
        html = (output / 'index.html').read_text()
        match = re.search(r'const recordings = (\[.*?\]);\nconst size', html, re.S)
        self.assertIsNotNone(match)
        rows = json.loads(match.group(1))
        self.assertEqual({r['word']: r['path'] for r in rows},
                         {word: '/static/' + row['path'] for word, row in manifest['words'].items()})
        self.assertNotIn('speechSynthesis', html)

    def test_google_clips_do_not_claim_human_recording_attribution(self):
        for word in ('class', 'school', 'hello', 'unknown-word'):
            self.assertIsNone(voca_audio_credit(word))

    def test_rollback_and_invalid_playback_metadata_are_bounded(self):
        with patch('app.services.voca_audio.audio_manifest', return_value={}):
            self.assertEqual(voca_playback_rate(), .94)
        for value in ('javascript:bad', float('nan'), 0, 3, True):
            with patch('app.services.voca_audio.audio_manifest', return_value={'playback_rate': value}):
                self.assertEqual(voca_playback_rate(), .94)


class ArchivedRecordingTests(TestCase):
    def test_original_manifest_and_all_licensed_assets_remain_intact(self):
        self.assertEqual(hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
                         'e581302c054d31fa48933950f3f5f4a33c8e2a751d5af84a3fc5fc8e9bd401b8')
        archive = json.loads(ARCHIVE.read_text())
        sources = json.loads((ROOT / 'app/data/voca_recorded_sources.json').read_text())['words']
        self.assertEqual(archive['voice'], 'human-recordings')
        self.assertEqual(set(archive['words']), set(sources))
        for word, record in archive['words'].items():
            self.assertEqual(hashlib.sha256((ROOT / 'app/static' / record['path']).read_bytes()).hexdigest(), record['sha256'])
            self.assertEqual(record['recording']['source_sha256'], sources[word]['source_sha256'])
            with patch('app.services.voca_audio.audio_manifest', return_value=archive):
                self.assertIsNotNone(voca_audio_credit(word))

    def test_historical_catalog_still_points_to_its_recordings(self):
        html = (ROOT / 'app/static/audio/voca/recorded-v2/credits.html').read_text()
        rows = json.loads(re.search(r'const recordings = (\[.*?\]);\nconst size', html, re.S).group(1))
        archive = json.loads(ARCHIVE.read_text())
        self.assertEqual(len(rows), 800)
        for row in rows:
            record = archive['words'][row['word']]
            self.assertEqual(row['path'], '/static/' + record['path'])
            self.assertEqual(row['source_url'], record['recording']['source_url'])

    def test_credit_rejects_untrusted_source_or_substituted_license(self):
        for replacement in ({'source_url': 'javascript:alert(1)'}, {'license_url': 'https://untrusted.invalid/'}):
            credit = {'license': 'CC0-1.0', 'license_url': 'https://creativecommons.org/publicdomain/zero/1.0/',
                      'source_url': 'https://commons.wikimedia.org/wiki/File:Example.wav', **replacement}
            with patch('app.services.voca_audio.audio_manifest', return_value={'words': {'class': {'recording': credit}}}):
                self.assertIsNone(voca_audio_credit('class'))
