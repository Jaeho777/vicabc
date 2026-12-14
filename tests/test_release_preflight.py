"""Deployment preflight is checked without SSH, app startup or a database."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest

from deploy.release_school import validate_release


class ReleasePreflightTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.stage = Path(self.tmp.name) / 'stage'
        self.project = Path(self.tmp.name) / 'project'
        self.stage.mkdir()
        self.project.mkdir()
        (self.stage / 'app').mkdir()
        (self.stage / 'app/demo.py').write_bytes(b'new')
        self.guard = {'app/demo.py': None}
        self.archive()

    def archive(self, name='app/demo.py', content=b'new', symlink=False):
        with tarfile.open(self.stage / 'release.tar.gz', 'w:gz') as bundle:
            entry = tarfile.TarInfo(name)
            entry.size = len(content)
            if symlink:
                entry.type, entry.linkname = tarfile.SYMTYPE, '/etc/passwd'
                entry.size = 0
                bundle.addfile(entry)
            else:
                bundle.addfile(entry, io.BytesIO(content))
        (self.stage / 'server-manifest.json').write_text(json.dumps(self.guard))

    def test_guarded_new_file(self):
        self.assertEqual(validate_release(self.stage, self.project), ['app/demo.py'])

    def test_guarded_existing_file(self):
        (self.project / 'app').mkdir()
        (self.project / 'app/demo.py').write_bytes(b'old')
        self.guard['app/demo.py'] = hashlib.sha256(b'old').hexdigest()
        self.archive()
        validate_release(self.stage, self.project)

    def test_missing_guard_is_rejected(self):
        self.guard = {}
        self.archive()
        with self.assertRaises(RuntimeError): validate_release(self.stage, self.project)

    def test_deleted_preflight_target_is_rejected(self):
        self.guard['app/demo.py'] = hashlib.sha256(b'old').hexdigest()
        self.archive()
        with self.assertRaises(RuntimeError): validate_release(self.stage, self.project)

    def test_unexpected_existing_target_is_rejected(self):
        (self.project / 'app').mkdir()
        (self.project / 'app/demo.py').write_bytes(b'other')
        with self.assertRaises(RuntimeError): validate_release(self.stage, self.project)

    def test_substituted_stage_file_is_rejected(self):
        (self.stage / 'app/demo.py').write_bytes(b'different')
        with self.assertRaises(RuntimeError): validate_release(self.stage, self.project)

    def test_archive_symlink_is_rejected(self):
        self.archive(symlink=True)
        with self.assertRaises(RuntimeError): validate_release(self.stage, self.project)

    def test_parent_path_is_rejected(self):
        self.guard = {'../escape': None}
        self.archive('../escape')
        with self.assertRaises(RuntimeError): validate_release(self.stage, self.project)
