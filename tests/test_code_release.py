"""Exercise code deployment and rollback using temporary files, never services/DB."""
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from deploy import release_code as release
from deploy.release_guard import checksum, safe_path


class CodeReleaseTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.stage, self.project, self.backups = [self.root / part for part in ('stage', 'project', 'backups')]
        for folder in (self.stage, self.project, self.backups):
            folder.mkdir()
        (self.project / 'app').mkdir()
        (self.project / 'app/example.py').write_text('old')
        self.payload = {'app/example.py': b'new', 'app/static/js/new.js': b'new static'}
        self.prepare()
        self.services = self.mock(release, 'service')
        self.health = self.mock(release, 'healthy_web')
        self.bootstrap = self.mock(release, 'require_bootstrap_disabled')
        self.commands = self.mock(release.subprocess, 'run')

    def mock(self, target, attribute):
        patcher = patch.object(target, attribute)
        mocked = patcher.start()
        self.addCleanup(patcher.stop)
        return mocked

    def prepare(self):
        guards = {}
        with tarfile.open(self.stage / 'release.tar.gz', 'w:gz') as bundle:
            for name, content in self.payload.items():
                source = self.stage / name
                source.parent.mkdir(parents=True, exist_ok=True)
                source.write_bytes(content)
                target = self.project / name
                guards[name] = checksum(target) if target.is_file() else None
                entry = tarfile.TarInfo(name)
                entry.size = len(content)
                bundle.addfile(entry, io.BytesIO(content))
        (self.stage / 'server-manifest.json').write_text(json.dumps(guards))
        (self.stage / 'preflight.json').write_text(json.dumps({
            'format': 'vicabc-code-preflight-v1', 'python_tests_passed': True, 'media_passed': True,
            'candidate': {name: hashlib.sha256(content).hexdigest() for name, content in self.payload.items()},
        }))

    def deploy(self):
        return release.deploy(self.stage, self.project, self.backups)

    def test_dry_preflight_changes_nothing(self):
        self.assertEqual(set(release.preflight(self.stage, self.project)), set(self.payload))
        self.assertEqual((self.project / 'app/example.py').read_text(), 'old')
        self.assertEqual(list(self.backups.iterdir()), [])
        self.services.assert_not_called()

    def test_deploy_backups_and_installs_all_files_without_db_command(self):
        backup = self.deploy()
        self.assertEqual((backup / 'files/app/example.py').read_text(), 'old')
        self.assertEqual((self.project / 'app/example.py').read_text(), 'new')
        self.assertEqual((self.project / 'app/static/js/new.js').read_text(), 'new static')
        self.assertEqual((self.project / 'app/static/js').stat().st_mode & 0o777, 0o755)
        self.assertEqual(json.loads((backup / 'result.json').read_text())['status'], 'deployed')
        self.assertEqual([call.args[0] for call in self.services.call_args_list], ['stop', 'start'])
        self.commands.assert_called_once()
        self.assertIn('scripts/verify_media.py', self.commands.call_args.args[0])

    def test_existing_file_mode_is_preserved(self):
        (self.project / 'app/example.py').chmod(0o640)
        self.deploy()
        self.assertEqual((self.project / 'app/example.py').stat().st_mode & 0o777, 0o640)

    def test_schema_files_require_a_different_plan(self):
        for name in ('app/models/user.py', 'app/config.py', 'app/__init__.py', 'app/school_setup.py'):
            with self.subTest(name=name):
                self.payload = {name: b'change'}
                self.prepare()
                with self.assertRaisesRegex(RuntimeError, 'migration plan'):
                    self.deploy()
        self.services.assert_not_called()

    def test_unchecked_or_mutated_test_proof_rejected(self):
        for field, value in [('python_tests_passed', False), ('media_passed', False), ('candidate', {})]:
            self.prepare()
            path = self.stage / 'preflight.json'
            proof = json.loads(path.read_text())
            proof[field] = value
            path.write_text(json.dumps(proof))
            with self.assertRaisesRegex(RuntimeError, 'prepare_release'):
                self.deploy()
        self.services.assert_not_called()

    def test_drift_rejected_before_service_stop(self):
        (self.project / 'app/example.py').write_text('someone else changed this')
        with self.assertRaisesRegex(RuntimeError, 'Production changed'):
            self.deploy()
        self.services.assert_not_called()

    def test_health_failure_restores_old_files_and_removes_new_code(self):
        self.health.side_effect = [RuntimeError('not healthy'), None]
        with self.assertRaisesRegex(RuntimeError, 'not healthy'):
            self.deploy()
        self.assertEqual((self.project / 'app/example.py').read_text(), 'old')
        self.assertFalse((self.project / 'app/static/js/new.js').exists())
        backup = next(self.backups.iterdir())
        self.assertEqual(json.loads((backup / 'result.json').read_text())['status'], 'rolled-back')

    def test_media_failure_rolls_back(self):
        self.commands.side_effect = RuntimeError('invalid media')
        with self.assertRaisesRegex(RuntimeError, 'invalid media'):
            self.deploy()
        self.assertEqual((self.project / 'app/example.py').read_text(), 'old')
        self.assertFalse((self.project / 'app/static/js/new.js').exists())

    def test_stopping_failure_does_not_install_anything(self):
        self.services.side_effect = RuntimeError('cannot stop')
        with self.assertRaises(RuntimeError):
            self.deploy()
        self.assertEqual((self.project / 'app/example.py').read_text(), 'old')
        self.assertFalse((self.project / 'app/static/js/new.js').exists())

    def test_manual_rollback_restores_files_not_db(self):
        backup = self.deploy()
        release.rollback(backup, self.project)
        self.assertEqual((self.project / 'app/example.py').read_text(), 'old')
        self.assertFalse((self.project / 'app/static/js/new.js').exists())
        self.assertEqual(json.loads((backup / 'result.json').read_text())['status'], 'rolled-back')

    def test_rollback_rejects_later_edits(self):
        backup = self.deploy()
        (self.project / 'app/example.py').write_text('a later release')
        self.services.reset_mock()
        with self.assertRaisesRegex(RuntimeError, 'changed after'):
            release.rollback(backup, self.project)
        self.services.assert_not_called()

    def test_rollback_rejects_damaged_backup(self):
        backup = self.deploy()
        (backup / 'files/app/example.py').write_text('damaged')
        with self.assertRaisesRegex(RuntimeError, 'integrity'):
            release.rollback_preflight(backup, self.project)

    def test_canonical_paths_and_symlinks(self):
        for name in ('../outside', '/etc/passwd', 'app//example.py', 'app/./example.py', '.env', ''):
            with self.subTest(name=name), self.assertRaises(RuntimeError):
                safe_path(self.project, name)
        (self.project / 'app/link').symlink_to(self.project / 'app', target_is_directory=True)
        with self.assertRaisesRegex(RuntimeError, 'Symlink'):
            safe_path(self.project, 'app/link/example.py')

    def test_bootstrap_on_refuses_to_deploy(self):
        self.bootstrap.side_effect = RuntimeError('startup writes enabled')
        with self.assertRaisesRegex(RuntimeError, 'startup writes'):
            self.deploy()
        self.services.assert_not_called()

    def retirement(self, name='tests/obsolete.py', content='reviewed old file'):
        target = self.project / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
        retired = {name: checksum(target)}
        (self.stage / 'retire-manifest.json').write_text(json.dumps(retired))
        path = self.stage / 'preflight.json'
        proof = json.loads(path.read_text())
        proof['retired'] = retired
        path.write_text(json.dumps(proof))
        return target

    def test_reviewed_retirement_is_backed_up_and_manual_rollback_restores_it(self):
        target = self.retirement()
        backup = self.deploy()
        self.assertFalse(target.exists())
        self.assertEqual((backup / 'files/tests/obsolete.py').read_text(), 'reviewed old file')
        release.rollback(backup, self.project)
        self.assertEqual(target.read_text(), 'reviewed old file')

    def test_health_failure_restores_retired_file_too(self):
        target = self.retirement()
        self.health.side_effect = [RuntimeError('not healthy'), None]
        with self.assertRaisesRegex(RuntimeError, 'not healthy'):
            self.deploy()
        self.assertEqual(target.read_text(), 'reviewed old file')

    def test_modified_retirement_target_is_never_removed(self):
        target = self.retirement()
        target.write_text('another developer changed it')
        with self.assertRaisesRegex(RuntimeError, 'changed since review'):
            self.deploy()
        self.assertTrue(target.is_file())
        self.services.assert_not_called()

    def test_candidate_file_cannot_also_be_retired(self):
        self.retirement('app/example.py', 'old')
        with self.assertRaisesRegex(RuntimeError, 'candidate file'):
            self.deploy()
        self.services.assert_not_called()

    def test_retirement_outside_release_tree_is_rejected(self):
        self.retirement('.env')
        with self.assertRaisesRegex(RuntimeError, 'release path'):
            self.deploy()
        self.services.assert_not_called()

    def test_unreviewed_retirement_proof_is_rejected(self):
        self.retirement()
        path = self.stage / 'preflight.json'
        proof = json.loads(path.read_text())
        proof.pop('retired')
        path.write_text(json.dumps(proof))
        with self.assertRaisesRegex(RuntimeError, 'prepare_release'):
            self.deploy()
        self.services.assert_not_called()

    def test_rollback_does_not_overwrite_recreated_retired_file(self):
        target = self.retirement()
        backup = self.deploy()
        target.write_text('new replacement')
        self.services.reset_mock()
        with self.assertRaisesRegex(RuntimeError, 'changed after release'):
            release.rollback(backup, self.project)
        self.assertEqual(target.read_text(), 'new replacement')
        self.services.assert_not_called()
