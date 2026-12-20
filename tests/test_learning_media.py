"""Speech UI and verified curriculum illustration lookup, on isolated data."""

import hashlib
import importlib.util
import json
from pathlib import Path
from unittest import TestCase
from unittest.mock import patch

from app.extensions import db
from app.services import bible_images
from app.services.bible_images import chapter_cover, crop_layout, story_pictures, story_visuals
import test_school as fixtures


class LearningMediaTests(TestCase):
    setUp = fixtures.SchoolTests.setUp
    tearDown = fixtures.SchoolTests.tearDown
    sign_in = fixtures.SchoolTests.sign_in

    def test_original_story_recording_is_primary_and_ai_is_hidden_backup(self):
        self.story.audio_filename = 'reference.m4a'
        db.session.commit()
        self.sign_in(self.student)
        html = self.client.get(f'/story/chapter/{self.chapter.id}/practice/1').get_data(as_text=True)
        self.assertLess(html.index('id="btn-replay-audio"'), html.index('id="btn-tts-listen"'))
        self.assertIn('id="btn-tts-listen" class="btn btn-outline-secondary d-none"', html)
        self.assertIn('playing.catch(showFallback)', html)

    def test_missing_original_recording_keeps_accessible_slower_ai_fallback(self):
        self.story.audio_filename = None
        db.session.commit()
        self.sign_in(self.student)
        html = self.client.get(f'/story/chapter/{self.chapter.id}/practice/1').get_data(as_text=True)
        self.assertNotIn('id="btn-replay-audio"', html)
        self.assertIn('id="btn-tts-listen" class="btn btn-outline-secondary"', html)
        self.assertIn('utterance.rate = 0.8', html)

    def test_school_search_hint_is_just_church_name(self):
        self.sign_in(self.admin)
        html = self.client.get('/school/?tab=organizations').get_data(as_text=True)
        self.assertIn('placeholder="교회 이름"', html)
        self.assertNotIn('placeholder="교회 이름·총관리자 이름·아이디"', html)

    def test_practice_uses_shared_player_and_retains_replay_after_two_listens(self):
        self.sign_in(self.student)
        html = self.client.get(f"/voca/level/{self.level.id}/practice/word/{self.word.id}").get_data(as_text=True)
        self.assertIn("js/speech-player.js", html)
        self.assertIn("js/speech-result.js", html)
        self.assertIn("window.VICSpeechResult.render", html)
        self.assertNotIn("${data.transcribed_text}", html)
        self.assertIn("if (state === 'ended')", html)
        self.assertIn("completedListens >= 2", html)
        self.assertIn('id="listening-status"', html)
        self.assertNotIn('id="speech-voice"', html)
        for removed in ('단어의 발음을 들어보세요.', '공통 영어 음원', '모든 기기에서 같은 영어 음원으로 재생합니다.'):
            self.assertNotIn(removed, html)
        for removed in ('미리 듣기', '전체 발음 듣기', 'speech-preview', 'speech-voice-note', 'previewUrl', 'bindPreviewControls'):
            self.assertNotIn(removed, html)
        self.assertIn('js/speech-player.js?v=20261215-voca-word-only-v3', html)
        self.assertNotIn('Google 미국 영어 발음', html)
        self.assertIn('audio/voca/google-neural2-v1/', html)
        self.assertIn('audioRate: 1', html)
        self.assertNotIn('실제 녹음', html)
        self.assertIn('id="btn-listen"', html)
        self.assertIn('id="btn-listen-again"', html)
        self.assertNotIn("document.querySelector('.listening-action').style.display = 'none'", html)
        self.assertNotIn("window.speechSynthesis.getVoices()", html)

    def test_vocabulary_strings_are_json_encoded_not_interpolated_into_javascript(self):
        self.word.word = 'say "hello" </script><script>bad()</script>'
        self.word.meaning = "뜻\\한글\n줄바꿈"
        db.session.commit()
        html = self.client.get(f"/voca/level/{self.level.id}/practice/word/{self.word.id}").get_data(as_text=True)
        self.assertIn('const vocabularyWord = "say \\"hello\\"', html)
        self.assertNotIn("</script><script>bad()", html)
        self.assertIn("const correctEnglish = vocabularyWord.toLowerCase()", html)

    def test_certification_listening_uses_the_same_player_and_safe_word_encoding(self):
        self.sign_in(self.student)
        with self.client.session_transaction() as session:
            session[f"exam_voca_level_{self.level.id}"] = [self.word.id]
        html = self.client.get(f"/exam/voca/level/{self.level.id}/exam/1").get_data(as_text=True)
        self.assertIn("js/speech-player.js", html)
        self.assertIn("js/speech-result.js", html)
        self.assertIn("window.VICSpeechResult.render", html)
        self.assertNotIn("${data.transcribed_text}", html)
        self.assertIn('id="listening-status"', html)
        self.assertNotIn('id="speech-voice"', html)
        for removed in ('단어의 발음을 들어보세요.', '공통 영어 음원', '모든 기기에서 같은 영어 음원으로 재생합니다.'):
            self.assertNotIn(removed, html)
        for removed in ('미리 듣기', '전체 발음 듣기', 'speech-preview', 'speech-voice-note', 'previewUrl', 'bindPreviewControls'):
            self.assertNotIn(removed, html)
        self.assertIn('js/speech-player.js?v=20261215-voca-word-only-v3', html)
        self.assertIn('id="btn-listen"', html)
        self.assertIn('id="btn-listen-again"', html)
        self.assertIn('audio/voca/google-neural2-v1/', html)
        self.assertIn('audioRate: 1', html)
        self.assertIn("speakWord(vocabularyWord)", html)
        self.assertNotIn("const utterance = new SpeechSynthesisUtterance", html)

    def test_edited_sentence_never_reuses_a_different_pptx_picture(self):
        entry = {"text_sha256": bible_images.text_digest("Original sentence."), "images": [bible_images.ASSET_PREFIX + "image.webp"]}
        with patch.object(bible_images, "image_manifest", return_value={"stories": {"1:1:1": entry}}):
            self.assertEqual(story_pictures(1, 1, 1, "Different sentence."), [])
            self.assertEqual(story_pictures(1, 1, 1, "Original sentence."), entry["images"])

    def test_manifest_never_returns_path_traversal_or_an_external_url(self):
        for bad in ("https://example.com/test.png", bible_images.ASSET_PREFIX + "../secret"):
            with patch.object(bible_images, "image_manifest", return_value={"chapters": {"1:1": bad}}):
                self.assertIsNone(chapter_cover(1, 1))

    def test_unmapped_practice_sentence_does_not_show_a_chapter_placeholder(self):
        self.sign_in(self.student)
        html = self.client.get(f"/story/chapter/{self.chapter.id}/practice/1").get_data(as_text=True)
        self.assertNotIn('class="story-reference-image"', html)


class IllustrationManifestTests(TestCase):
    def test_all_738_sentences_and_71_covers_have_verified_immutable_assets(self):
        manifest = json.loads(bible_images.MANIFEST.read_text())
        self.assertEqual(len(manifest["stories"]), 738)
        self.assertEqual(len(manifest["chapters"]), 71)
        assets = {a["path"]: a for a in manifest["assets"]}
        static = Path(__file__).resolve().parents[1] / "app/static"
        for path, asset in assets.items():
            self.assertTrue(bible_images.safe_image_path(path))
            self.assertEqual(hashlib.sha256((static / path).read_bytes()).hexdigest(), asset["sha256"])
        for entry in manifest["stories"].values():
            self.assertTrue(entry["images"])
            self.assertTrue(all(p in assets for p in entry["images"]))

    def test_first_chapter_changes_picture_at_the_original_slide_boundary(self):
        manifest = json.loads(bible_images.MANIFEST.read_text())
        first, seventh, eighth = (manifest["stories"][f"1:1:{i}"] for i in (1, 7, 8))
        self.assertEqual(first["slide"], 2)
        self.assertEqual(first["images"], seventh["images"])
        self.assertNotEqual(first["images"], eighth["images"])
        self.assertEqual(eighth["slide"], 3)

    def test_importer_keeps_frontmost_replacement_but_preserves_side_by_side_art(self):
        path = Path(__file__).resolve().parents[1] / "scripts/import_bible_story_images.py"
        spec = importlib.util.spec_from_file_location("bible_importer", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        old = {"rectangle": [0, 0, 100, 100]}
        replacement = {"rectangle": [2, 2, 98, 98]}
        beside = {"rectangle": [150, 0, 100, 100]}
        self.assertEqual(module.visible_pictures([old, replacement]), [replacement])
        self.assertEqual(module.visible_pictures([beside, replacement]), [replacement, beside])
        self.assertEqual(module.text_digest('“God’s Word.”'), bible_images.text_digest('"God\'s Word."'))

    def test_reviewed_spies_and_wilderness_replace_the_unrelated_jericho_scene(self):
        manifest = bible_images.image_manifest()
        spy = manifest["stories"]["3:9:4"]["images"]
        wilderness = manifest["stories"]["1:8:1"]["images"]
        for number in (7, 8, 9, 10, 11):
            entry = manifest["stories"][f"3:9:{number}"]
            self.assertEqual(entry["slide"], 28)  # Retain the original text source.
            self.assertEqual(entry["images"], spy if number < 9 else wilderness)
            self.assertIn("reason", entry["reviewed_image_source"])
            self.assertNotIn("890b0a5efab7aaff03b6", " ".join(entry["images"]))

    def test_original_crop_is_available_only_for_the_verified_sentence(self):
        manifest = bible_images.image_manifest()
        for key in ("4:11:5", "4:11:6", "6:7:9", "6:7:10", "6:7:11"):
            grade, chapter, order = map(int, key.split(":"))
            entry = manifest["stories"][key]
            with patch.object(bible_images, "text_digest", return_value=entry["text_sha256"]):
                visual = story_visuals(grade, chapter, order, "verified sentence")[0]
            self.assertGreater(visual["crop"]["width"], 100)
            self.assertGreater(visual["crop"]["aspect_ratio"], 0)
            self.assertEqual(story_visuals(grade, chapter, order, "unrelated edited text"), [])

    def test_drawingml_crop_uses_numeric_geometry_and_rejects_invalid_values(self):
        layout = crop_layout({"l": 10000, "r": 10000}, 1000, 500)
        self.assertEqual(layout["aspect_ratio"], 1.6)
        self.assertEqual(layout["width"], 125)
        self.assertEqual(layout["left"], -12.5)
        for bad in ({"l": "0; color:red"}, {"l": -1}, {"r": 100000}, {"l": 50000, "r": 50000}, {"url": 1}):
            with self.assertRaises(ValueError):
                crop_layout(bad, 1000, 500)

    def test_reviewer_exception_fails_closed_after_text_or_artwork_changes(self):
        path = Path(__file__).resolve().parents[1] / "scripts/import_bible_story_images.py"
        spec = importlib.util.spec_from_file_location("reviewed_bible_importer", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        corrections = {"illustrations": [{"sentences": {"3:9:7": "expected"}, "expected_slide": 28,
            "source_grade": 3, "source_slide": 27, "source_images_sha256": ["reviewed"], "reason": "reviewed"}]}
        decks = {3: [{"number": 27, "pictures": [{"source_sha256": "reviewed"}]}]}
        selected, review = module.reviewed_slide("3:9:7", "expected", {"number": 28}, decks, corrections)
        self.assertEqual(selected["number"], 27)
        self.assertEqual(review["grade"], 3)
        with self.assertRaises(ValueError):
            module.reviewed_slide("3:9:7", "edited", {"number": 28}, decks, corrections)
        decks[3][0]["pictures"][0]["source_sha256"] = "changed"
        with self.assertRaises(ValueError):
            module.reviewed_slide("3:9:7", "expected", {"number": 28}, decks, corrections)
