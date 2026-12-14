"""Curriculum tiles count saved items, never days, visits-as-passes or repeats."""

import unittest

from app.services.learning_map import build_learning_map
from app.services.student_registration import grade_label, student_details


def item(key, domain="voca", stage="단계 A", stage_key="A", number=1):
    return {
        "domain": domain,
        "key": key,
        "stage": stage,
        "stage_key": stage_key,
        "number": number,
    }


class LearningMapTests(unittest.TestCase):
    def test_one_cell_per_stage_and_all_stages_including_unstarted_remain(self):
        entries = [item("1"), item("2", number=2), item("3", stage_key="B")]
        report = build_learning_map(entries, {("voca", "1")}, set(), {})
        voca = report["areas"][0]
        self.assertEqual(len(voca["stages"]), 2)
        self.assertEqual([s["tone"] for s in voca["stages"]], [2, 0])
        self.assertEqual(voca["touched_stages"], 1)
        self.assertEqual(voca["total"], 3)

    def test_stable_stage_keys_distinguish_identical_chapter_titles(self):
        report = build_learning_map(
            [item("1", stage_key="A"), item("2", stage_key="B")], set(), set(), {}
        )
        self.assertEqual(len(report["areas"][0]["stages"]), 2)

    def test_legacy_scopes_without_stage_keys_keep_saved_order_and_titles(self):
        entries = [
            {"domain": "story", "key": "5", "stage": "두 번째 제목", "number": 2},
            {"domain": "story", "key": "6", "stage": "첫 번째 제목", "number": 1},
        ]
        report = build_learning_map(entries, {("story", "6")}, set(), {})
        bible = report["areas"][2]
        self.assertEqual(
            [s["title"] for s in bible["stages"]], ["두 번째 제목", "첫 번째 제목"]
        )

    def test_progress_is_unique_items_over_whole_scope_not_average_of_domains(self):
        entries = [
            item("1"),
            item("2", number=2),
            item("1", "story"),
            item("1:1", "village"),
        ]
        report = build_learning_map(
            entries, {("voca", "1"), ("village", "1:1"), ("voca", "outside")}, set(), {}
        )
        self.assertEqual(
            (report["attempted"], report["total"], report["percent"]), (2, 4, 50)
        )

    def test_duplicate_entries_and_repeated_attempts_do_not_inflate_total(self):
        report = build_learning_map([item("1"), item("1")], {("voca", "1")}, set(), {})
        self.assertEqual((report["attempted"], report["total"]), (1, 1))

    def test_current_position_uses_fixed_item_number_not_random_attempt_order(self):
        positions = {"voca": {"key": "2", "recorded_at": None}}
        report = build_learning_map(
            [item("1"), item("2", stage_key="B", number=9)], set(), set(), positions
        )
        position = report["areas"][0]["position"]
        self.assertEqual((position["stage_number"], position["item_number"]), (2, 9))
        self.assertTrue(report["areas"][0]["stages"][1]["current"])

    def test_out_of_scope_position_does_not_fabricate_a_current_stage(self):
        report = build_learning_map(
            [item("1")], set(), set(), {"voca": {"key": "outside", "recorded_at": None}}
        )
        self.assertTrue(report["areas"][0]["outside_scope"])
        self.assertIsNone(report["areas"][0]["position"])

    def test_village_fully_opened_is_never_a_completion_claim(self):
        report = build_learning_map(
            [item("1:1", "village")], {("village", "1:1")}, {("village", "1:1")}, {}
        )
        stage = report["areas"][1]["stages"][0]
        self.assertEqual(stage["tone"], 3)
        self.assertIsNone(stage["done"])

    def test_no_scope_has_no_percentage_not_zero_or_full_completion(self):
        report = build_learning_map([], set(), set(), {})
        self.assertIsNone(report["percent"])
        self.assertTrue(all(a["position"] is None for a in report["areas"]))

    def test_all_four_tones_reflect_attempted_proportion(self):
        entries = [item(str(i), stage_key=str(i // 4)) for i in range(16)]
        seen = {("voca", str(i)) for i in [4, 8, 9, 12, 13, 14, 15]}
        stages = build_learning_map(entries, seen, set(), {})["areas"][0]["stages"]
        self.assertEqual([s["tone"] for s in stages], [0, 1, 2, 3])


class StudentRegistrationTests(unittest.TestCase):
    def test_grade_and_normalized_phone_fit_existing_schema(self):
        self.assertEqual(
            student_details("초등:3", "010-0000-0000"),
            {"education_level": "초등", "grade": 3, "phone": "01000000000"},
        )
        self.assertEqual(
            student_details("고등:2", "+82 10 0000 0000")["phone"], "+821000000000"
        )

    def test_invalid_and_control_character_fields_are_rejected(self):
        for grade, phone in [
            (None, "01000000000"),
            ("초등:7", "01000000000"),
            ("고등:6", "01000000000"),
            ("초등:1", "<script>"),
            ("초등:1", "010\n00000000"),
            ("초등:1", "123"),
            ("초등:1", "1" * 30),
        ]:
            with self.subTest(grade=grade, phone=phone), self.assertRaises(ValueError):
                student_details(grade, phone)
