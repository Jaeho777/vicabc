"""Archive safety and retention without root, SSH, MySQL or a live service."""
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from deploy.recovery import safe_extract, sha256
from scripts import managed_backup


class RecoverySafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.destination = self.root / 'restored'
        self.destination.mkdir()

    def archive(self, name, kind=tarfile.REGTYPE):
        target = self.root / 'input.tar.gz'
        with tarfile.open(target, 'w:gz') as bundle:
            entry = tarfile.TarInfo(name)
            entry.type = kind
            if kind == tarfile.REGTYPE:
                entry.size = 4
                bundle.addfile(entry, io.BytesIO(b'test'))
            else:
                entry.linkname = '/etc/passwd'
                bundle.addfile(entry)
        return target

    def test_regular_files_restore_inside_private_destination(self):
        safe_extract(self.archive('./project/example.txt'), self.destination)
        self.assertEqual((self.destination / 'project/example.txt').read_bytes(), b'test')

    def test_parent_traversal_is_rejected(self):
        with self.assertRaises(ValueError):
            safe_extract(self.archive('../escaped'), self.destination)

    def test_absolute_member_is_rejected(self):
        with self.assertRaises(ValueError):
            safe_extract(self.archive('/etc/escaped'), self.destination)

    def test_links_and_devices_are_rejected(self):
        for kind in (tarfile.SYMTYPE, tarfile.LNKTYPE, tarfile.CHRTYPE):
            with self.subTest(kind=kind), self.assertRaises(ValueError):
                safe_extract(self.archive('link', kind), self.destination)

    def test_existing_files_are_never_overwritten(self):
        (self.destination / 'kept').write_bytes(b'keep')
        with self.assertRaises(FileExistsError):
            safe_extract(self.archive('kept'), self.destination)
        self.assertEqual((self.destination / 'kept').read_bytes(), b'keep')

    def test_retention_only_removes_own_completed_archives_over_seven(self):
        for index in range(9):
            (self.root / f'daily-v1-{index:03}.tar.gz.age').write_bytes(b'ciphertext')
        foreign = self.root / 'original-backup.tar.gz'
        foreign.write_bytes(b'preserve')
        with patch.object(managed_backup, 'DESTINATION', self.root):
            managed_backup.rotate()
        self.assertEqual(len(list(self.root.glob('daily-v1-*.tar.gz.age'))), 7)
        self.assertTrue(foreign.exists())

    def test_resume_does_not_start_a_service_without_our_stop_marker(self):
        with patch.object(managed_backup, 'STOP_MARKER', self.root / 'missing'), patch.object(managed_backup, 'run') as run:
            managed_backup.resume_web()
        run.assert_not_called()

    def test_resume_restarts_and_removes_only_our_marker(self):
        marker = self.root / 'stopped'
        marker.write_text('test')
        with patch.object(managed_backup, 'STOP_MARKER', marker), patch.object(managed_backup, 'run') as run:
            managed_backup.resume_web()
        run.assert_called_once_with('systemctl', 'start', 'voca_app')
        self.assertFalse(marker.exists())

    def test_encryption_failure_never_replaces_a_previous_good_backup(self):
        archive = self.root / 'plain.tar.gz'
        archive.write_bytes(b'private fixture')
        target = self.root / 'new.tar.gz.age'
        with patch.object(managed_backup, 'run', side_effect=RuntimeError('crypto unavailable')):
            with self.assertRaises(RuntimeError):
                managed_backup.encrypt(archive, target, 'age1test')
        self.assertFalse(target.exists())
        self.assertFalse(target.with_suffix('.age.partial').exists())
        self.assertEqual(archive.read_bytes(), b'private fixture')

    def test_existing_backup_is_never_overwritten(self):
        target = self.root / 'kept.age'
        target.write_bytes(b'kept')
        with self.assertRaises(RuntimeError):
            managed_backup.encrypt(self.root / 'unused', target, 'age1test')
        self.assertEqual(target.read_bytes(), b'kept')
