"""Network-free checks for the offline, licensed original download pipeline."""
import hashlib
import importlib.util
import json
from pathlib import Path
import tempfile
import sys
from unittest import TestCase
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('recorded_fetch', ROOT / 'scripts/fetch_voca_recordings.py')
fetch = importlib.util.module_from_spec(spec)
spec.loader.exec_module(fetch)
build_spec = importlib.util.spec_from_file_location('recorded_build', ROOT / 'scripts/import_voca_recordings.py')
builder = importlib.util.module_from_spec(build_spec)
with patch.dict(sys.modules, {'fetch_voca_recordings': fetch}):
    build_spec.loader.exec_module(builder)


class RecordedOriginalTests(TestCase):
    def setUp(self):
        self.licenses = json.loads((ROOT / 'app/data/voca_recording_licenses.json').read_text())
        self.original = b'test original bytes'
        self.source = {
            'input_filename': 'source.wav',
            'source_sha256': hashlib.sha256(self.original).hexdigest(),
            'source_sha1': hashlib.sha1(self.original).hexdigest(),
            'license': 'CC0-1.0',
            'license_url': self.licenses['CC0-1.0']['url'],
            'source_url': 'https://commons.wikimedia.org/wiki/File:Example.wav',
            'download_url': 'https://upload.wikimedia.org/wikipedia/commons/0/00/Example.wav',
            'creator': 'Test speaker',
            'title': 'Example recording',
            'language': 'en',
        }

    def test_all_pinned_sources_pass_strict_validation(self):
        sources = json.loads((ROOT / 'app/data/voca_recorded_sources.json').read_text())['words']
        for source in sources.values():
            fetch.validate_source(source, self.licenses)

    def test_download_validator_rejects_unsafe_paths_hosts_and_unapproved_licenses(self):
        for replacement in (
            {'input_filename': '../escape.wav'},
            {'input_filename': '..\\escape.wav'},
            {'download_url': 'https://example.org/anything.wav'},
            {'download_url': 'https://upload.wikimedia.org.evil.invalid/wikipedia/commons/x.wav'},
            {'download_url': self.source['download_url'] + '?token=unexpected'},
            {'license': 'not-a-free-license'},
            {'license_url': 'https://untrusted.invalid/'},
            {'source_sha256': ''},
            {'creator': ''},
            {'title': ''},
            {'language': 'not-English'},
        ):
            with self.subTest(replacement=replacement), self.assertRaises(ValueError):
                fetch.validate_source(dict(self.source, **replacement), self.licenses)

    def test_verified_cached_original_does_not_make_a_network_request(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(fetch, 'urlopen') as network:
            destination = Path(directory)
            (destination / self.source['input_filename']).write_bytes(self.original)
            fetch.fetch_original(self.source, destination)
            network.assert_not_called()

    def test_changed_cached_original_is_not_overwritten_or_accepted(self):
        with tempfile.TemporaryDirectory() as directory, patch.object(fetch, 'urlopen') as network:
            destination = Path(directory)
            target = destination / self.source['input_filename']
            target.write_bytes(b'wrong')
            with self.assertRaises(ValueError):
                fetch.fetch_original(self.source, destination)
            self.assertEqual(target.read_bytes(), b'wrong')
            network.assert_not_called()

    def test_bad_download_is_rejected_before_creating_an_original(self):
        response = type('Response', (), {'url': self.source['download_url'], 'read': lambda _s, _n: b'wrong'})()
        with tempfile.TemporaryDirectory() as directory, patch.object(fetch, 'urlopen') as network:
            network.return_value.__enter__.return_value = response
            destination = Path(directory)
            with self.assertRaises(ValueError):
                fetch.fetch_original(self.source, destination)
            self.assertFalse((destination / self.source['input_filename']).exists())

    def test_partial_inventory_is_rejected_before_loading_audio_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / 'app/data'
            data.mkdir(parents=True)
            (data / 'voca_recorded_sources.json').write_text(json.dumps({'words': {'class': self.source}}))
            (data / 'voca_recording_licenses.json').write_text(json.dumps(self.licenses))
            original = json.dumps({'words': {'class': {}, 'school': {}}})
            (data / 'voca_audio.json').write_text(original)
            with self.assertRaisesRegex(ValueError, 'Every vocabulary word'):
                builder.build(root / 'originals', root)
            self.assertEqual((data / 'voca_audio.json').read_text(), original)

    def test_catalog_escapes_script_closing_tags_and_preserves_license_links(self):
        credit = dict(self.source, title='Test </script><script>bad()</script>')
        html = builder.catalog_html({'words': {'word': {'path': 'audio/example.mp3', 'recording': credit}}}, self.licenses)
        self.assertNotIn('Test </script>', html)
        self.assertIn('Test \\u003c/script', html)
        self.assertIn(self.licenses['CC0-1.0']['url'], html)
        self.assertNotIn('__RECORDINGS_JSON__', html)

    def test_source_word_mismatch_is_rejected_before_loading_audio_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / 'app/data'
            data.mkdir(parents=True)
            (data / 'voca_recorded_sources.json').write_text(json.dumps({'words': {'class': dict(self.source, word='different')}}))
            (data / 'voca_recording_licenses.json').write_text(json.dumps(self.licenses))
            (data / 'voca_audio.json').write_text(json.dumps({'words': {'class': {}}}))
            with self.assertRaisesRegex(ValueError, 'Source word'):
                builder.build(root / 'originals', root)

    def test_corrupt_original_is_rejected_before_loading_audio_dependencies(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            data = root / 'app/data'
            data.mkdir(parents=True)
            originals = root / 'originals'
            originals.mkdir()
            (originals / self.source['input_filename']).write_bytes(b'corrupt')
            (data / 'voca_recorded_sources.json').write_text(json.dumps({'words': {'class': dict(self.source, word='class')}}))
            (data / 'voca_recording_licenses.json').write_text(json.dumps(self.licenses))
            original = json.dumps({'words': {'class': {}}})
            (data / 'voca_audio.json').write_text(original)
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                builder.build(originals, root)
            self.assertEqual((data / 'voca_audio.json').read_text(), original)

    def test_provider_retry_after_is_respected(self):
        self.assertEqual(fetch.retry_after_seconds('120'), 120)
        self.assertEqual(fetch.retry_after_seconds(None), 60)
        self.assertEqual(fetch.retry_after_seconds('-1'), 1)
