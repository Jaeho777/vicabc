"""Narrow audio deployer cannot modify unrelated runtime or settings."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('voca_release', ROOT / 'deploy/release_voca_audio.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class VocaReleaseTests(TestCase):
    def test_runtime_allowlist_excludes_auth_database_and_bible_changes(self):
        for name in ('app/routes/auth.py', 'app/config.py', 'app/models/user.py',
                     'app/data/bible_story_images.json', '.env', 'instance/app.db'):
            self.assertFalse(module.allowed_file(name))
        for name in ('app/data/voca_audio.json', 'app/static/js/speech-player.js',
                     'app/static/audio/voca/google-neural2-v1/example.mp3'):
            self.assertTrue(module.allowed_file(name))

    def test_atomic_copy_is_readable_and_preserves_unrelated_files(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = root / 'source'
            source.write_bytes(b'new')
            unrelated = root / 'unrelated'
            unrelated.write_bytes(b'keep')
            target = root / 'nested/audio/file.mp3'
            module.install_file(source, target)
            self.assertEqual(target.read_bytes(), b'new')
            self.assertEqual(target.stat().st_mode & 0o777, 0o644)
            self.assertEqual(target.parent.stat().st_mode & 0o777, 0o755)
            self.assertEqual(unrelated.read_bytes(), b'keep')
