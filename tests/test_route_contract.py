"""Refactoring must preserve URL/endpoint contracts and compilable templates."""

import json
from pathlib import Path
from unittest import TestCase

from support.school import isolated_app


class RouteContractTests(TestCase):
    def test_existing_school_and_bible_routes_are_unchanged(self):
        app = isolated_app()
        expected = json.loads((Path(__file__).parent / "support/route_contract.json").read_text())
        actual = sorted([
            [rule.endpoint, str(rule), sorted(rule.methods)]
            for rule in app.url_map.iter_rules()
            if rule.endpoint.startswith(("school.", "story."))
        ])
        self.assertEqual(actual, expected)

    def test_all_templates_compile_without_duplicated_blocks(self):
        app = isolated_app()
        for name in app.jinja_env.list_templates():
            with self.subTest(template=name):
                app.jinja_env.get_template(name)
