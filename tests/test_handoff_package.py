import json
from pathlib import Path
import subprocess
import tempfile
import unittest
import zipfile

from scripts.package_handoff import allowed, package, sha256_file


class HandoffPackageTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.repo, self.output = self.root / 'repo', self.root / 'output'
        self.repo.mkdir()
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        (self.repo / 'README.md').write_text('synthetic fixture')
        self.commit()

    def commit(self):
        subprocess.run(['git', '-C', str(self.repo), 'add', '.'], check=True)
        subprocess.run(['git', '-C', str(self.repo), '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', '-c', 'commit.gpgsign=false', 'commit', '-qm', 'fixture'], check=True)

    def test_complete_archive_and_receipt(self):
        result = package(self.repo, self.output)
        archive = self.output / result['archive']
        self.assertEqual(sha256_file(archive), result['sha256'])
        with zipfile.ZipFile(archive) as bundle:
            self.assertIsNone(bundle.testzip())
            self.assertEqual(bundle.read('vicabc/README.md'), b'synthetic fixture')
            metadata = json.loads(bundle.read('vicabc/HANDOFF-MANIFEST.json'))
            self.assertEqual(set(metadata['files']), {'README.md'})
            self.assertEqual(metadata['git_commit'], result['git_commit'])

    def test_refuses_dirty_checkout(self):
        (self.repo / 'README.md').write_text('uncommitted')
        with self.assertRaisesRegex(ValueError, 'Commit/review'):
            package(self.repo, self.output)

    def test_refuses_tracked_secrets(self):
        (self.repo / '.env').write_text('fixture only')
        self.commit()
        with self.assertRaisesRegex(ValueError, 'Private/generated'):
            package(self.repo, self.output)

    def test_refuses_overwrite_and_output_in_checkout(self):
        package(self.repo, self.output)
        with self.assertRaises(FileExistsError):
            package(self.repo, self.output)
        with self.assertRaises(ValueError):
            package(self.repo, self.repo / 'output')

    def test_file_policy_separates_examples_and_private_data(self):
        self.assertTrue(allowed('.env.example'))
        self.assertTrue(allowed('sql/20260405_story_certifications_add_chapter.sql'))
        for name in ('.env.production', 'database.sql', 'instance/notice.pptx', 'backups/archive.zip', 'key.agekey', 'data.sqlite3', '._README.md'):
            self.assertFalse(allowed(name), name)
