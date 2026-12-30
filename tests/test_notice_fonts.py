"""The converter must replace Korean deck fonts the server does not have."""

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from scripts import render_notice_preview as renderer


class NoticeFontTests(unittest.TestCase):
    def test_settings_replace_missing_fonts_and_keep_system_settings(self):
        root = ElementTree.fromstring(renderer.font_settings().encode())
        replaced = {
            rule.findtext("test/string"): rule.findtext("edit/string") for rule in root.findall("match")
        }
        self.assertEqual(replaced["맑은 고딕"], "NanumGothic")
        self.assertEqual(replaced["Malgun Gothic"], "NanumGothic")
        self.assertEqual(replaced["메이플스토리"], "NanumSquareRound")
        self.assertEqual(replaced["함초롬바탕"], "NanumMyeongjo")
        self.assertEqual(root.findtext("include"), "/etc/fonts/fonts.conf")

    def test_office_process_receives_the_settings_from_its_scratch_folder(self):
        class Stop(Exception):
            pass

        with tempfile.TemporaryDirectory() as temporary:
            job = Path(temporary).resolve()
            (job / "scratch").mkdir()
            (job / "input.pptx").write_bytes(b"deck")
            with (
                patch.object(renderer.os, "geteuid", return_value=998),
                patch.object(renderer.subprocess, "run", side_effect=Stop) as run,
                self.assertRaises(Stop),
            ):
                renderer.render(job, 100, 200 * 1024 * 1024)
            config = Path(run.call_args.kwargs["env"]["FONTCONFIG_FILE"])
            self.assertEqual(config, job / "scratch" / "fonts.conf")
            self.assertEqual(config.read_text(encoding="utf-8"), renderer.font_settings())


if __name__ == "__main__":
    unittest.main()
