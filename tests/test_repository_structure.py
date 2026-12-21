"""Keep handoff entrypoints, test fixtures and active documentation unambiguous."""

import ast
from pathlib import Path
import re
from unittest import TestCase
from urllib.parse import unquote, urlsplit

ROOT = Path(__file__).resolve().parents[1]


class RepositoryStructureTests(TestCase):
    def test_tests_share_support_modules_not_other_test_suites(self):
        for path in (ROOT / 'tests').glob('test_*.py'):
            for node in ast.walk(ast.parse(path.read_text())):
                names = ([node.module or ''] if isinstance(node, ast.ImportFrom)
                         else [alias.name for alias in node.names] if isinstance(node, ast.Import) else [])
                for name in names:
                    self.assertFalse(name.startswith('test_'), f'{path.name}: use tests/support, not {name}')

    def test_capture_tool_is_single_and_named_by_purpose(self):
        self.assertEqual(sorted(path.name for path in (ROOT / 'scripts').glob('capture*.mjs')),
                         ['capture_screens.mjs'])

    def test_unsafe_legacy_root_commands_and_server_probe_are_retired(self):
        for name in ('init_db.py', 'create_admin.py', 'app/static/server_check.txt'):
            self.assertFalse((ROOT / name).exists(), name)

    def test_active_document_links_resolve_in_source_zip_too(self):
        paths = [ROOT / 'README.md', ROOT / 'scripts/README.md',
                 *(ROOT / 'docs').glob('*.md'), *(ROOT / 'docs/features').glob('*.md')]
        for path in paths:
            for link in re.findall(r'\]\(([^)]+)\)', path.read_text()):
                parsed = urlsplit(link)
                if parsed.scheme or parsed.netloc or not parsed.path or parsed.path.startswith('/'):
                    continue
                self.assertTrue((path.parent / unquote(parsed.path)).exists(), f'{path.name}: {link}')
