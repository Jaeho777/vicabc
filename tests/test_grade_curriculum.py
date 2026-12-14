"""Progress counts completed work; Village views never become completion."""

import copy
import unittest
from datetime import datetime
from types import SimpleNamespace

from app.services.grade_curriculum import (
    default_grade,
    entries_for_grade,
    grade_learning_map,
    unit_numbers,
)


def curriculum():
    entries = []
    for number in range(1, 17):
        for domain in ("voca", "village"):
            count = 12 if domain == "village" else 8
            for item in range(1, count + 1):
                entries.append(
                    {
                        "domain": domain,
                        "key": f"{number}:{item}",
                        "stage": f"Village {number}",
                        "stage_key": f"{domain}:{number}",
                        "number": item,
                    }
                )
    return entries


class GradeCurriculumTests(unittest.TestCase):
    def setUp(self):
        self.entries = curriculum()

    def report(self, studied=None, completed=None, grade=2, entries=None):
        return grade_learning_map(
            self.entries if entries is None else entries,
            studied or set(),
            completed or set(),
            {},
            grade,
        )

    def test_confirmed_mapping_applies_to_voca_and_village(self):
        self.assertEqual(unit_numbers(2), (5, 6, 7, 8))
        self.assertEqual(unit_numbers(4, 2), (15, 16))
        with self.assertRaises(ValueError):
            unit_numbers(5)

    def test_grade_two_voca_excludes_other_grades(self):
        voca = self.report()["areas"][0]
        self.assertEqual(voca["total"], 32)
        self.assertEqual([s["number"] for s in voca["stages"]], [5, 6, 7, 8])
        self.assertEqual(voca["scope_label"], "2학년")

    def test_all_twelve_village_lessons_are_retained(self):
        village = self.report()["areas"][1]
        self.assertEqual(village["total"], 48)
        self.assertEqual([s["total"] for s in village["stages"]], [12] * 4)
        self.assertEqual(village["scope_label"], "2학년")

    def test_village_lesson_seven_and_twelve_count_as_views(self):
        village = self.report(studied={("village", "5:7"), ("village", "8:12")})[
            "areas"
        ][1]
        self.assertEqual(village["progress_count"], 2)
        self.assertEqual(village["percent"], 4.2)
        self.assertEqual(village["metric_label"], "열람률")

    def test_attempted_words_do_not_count_as_completed(self):
        voca = self.report(studied={("voca", "5:1")})["areas"][0]
        self.assertEqual(voca["attempted"], 1)
        self.assertEqual(voca["percent"], 0)
        self.assertEqual(voca["progress_count"], 0)

    def test_completed_words_count_once_and_ignore_other_grades(self):
        keys = {("voca", "5:1"), ("voca", "1:1")}
        voca = self.report(studied=keys, completed=keys)["areas"][0]
        self.assertEqual(voca["progress_count"], 1)
        self.assertEqual(voca["percent"], 3.1)

    def test_missing_voca_unit_does_not_create_fake_hundred_percent(self):
        entries = [
            e
            for e in self.entries
            if not (e["domain"] == "voca" and e["stage"] == "Village 7")
        ]
        keys = {(e["domain"], e["key"]) for e in entries}
        voca = self.report(keys, keys, entries=entries)["areas"][0]
        self.assertEqual(voca["missing_units"], [7])
        self.assertIsNone(voca["percent"])

    def test_legacy_vocabulary_is_not_added_to_visible_voca_denominator(self):
        entries = self.entries + [
            {
                "domain": "voca",
                "key": "legacy",
                "stage": "초등2-G11-카페",
                "number": 1,
            }
        ]
        self.assertEqual(self.report(entries=entries)["areas"][0]["total"], 32)

    def test_bible_follows_actual_grade_and_not_voca_mapping(self):
        entries = self.entries + [
            {
                "domain": "story",
                "key": "bible",
                "number": 1,
                "stage": "성경 이야기",
                "stage_key": "chapter:99",
                "curriculum_number": 99,
                "grade": 6,
                "semester": 1,
            }
        ]
        bible = self.report(completed={("story", "bible")}, grade=6, entries=entries)[
            "areas"
        ][2]
        self.assertEqual(bible["total"], 1)
        self.assertEqual(bible["percent"], 100)
        self.assertEqual(bible["scope_label"], "6학년")
        self.assertEqual(self.report(grade=2, entries=entries)["areas"][2]["total"], 0)

    def test_unknown_grade_is_not_silently_first_grade(self):
        self.assertIsNone(
            default_grade(SimpleNamespace(grade=0, education_level="초등"))
        )
        self.assertEqual(self.report(grade=None)["areas"][0]["total"], 128)
        self.assertEqual(
            self.report(grade=None)["areas"][0]["scope_label"], "전체 과정"
        )

    def test_registered_sixth_grade_is_supported(self):
        self.assertEqual(
            default_grade(SimpleNamespace(grade=6, education_level="초등")), 6
        )
        self.assertIsNone(self.report(grade=6)["areas"][0]["percent"])

    def test_different_scopes_and_view_rates_have_no_combined_completion(self):
        keys = {(e["domain"], e["key"]) for e in entries_for_grade(self.entries, 2)}
        self.assertIsNone(self.report(keys, keys)["percent"])

    def test_saved_scope_is_not_rewritten(self):
        before = copy.deepcopy(self.entries)
        self.report()
        self.assertEqual(self.entries, before)

    def test_invalid_grade_rejected(self):
        with self.assertRaises(ValueError):
            entries_for_grade(self.entries, 7)

    def test_grade_two_has_four_local_lesson_numbers_in_each_area(self):
        for area in self.report()["areas"][:2]:
            self.assertEqual(area["learning_caption"], "학습 상태")
            self.assertEqual([s["lesson"] for s in area["stages"]], [1, 2, 3, 4])
            self.assertEqual(
                [s["label"] for s in area["stages"]],
                [f"2학년 {n}과" for n in range(1, 5)],
            )

    def test_all_twelve_opened_lessons_are_viewed_not_certified(self):
        viewed = {("village", f"5:{n}") for n in range(1, 13)}
        area = self.report(studied=viewed)["areas"][1]
        self.assertEqual(area["stages"][0]["state"], "viewed")
        self.assertEqual(area["stages"][0]["state_label"], "인증완료")
        self.assertEqual(area["certification_label"], "2학년 1과")

    def test_missing_course_keeps_its_lesson_number_and_no_active_link(self):
        entries = [
            e
            for e in self.entries
            if not (e["domain"] == "voca" and e["stage"] == "Village 7")
        ]
        box = self.report(entries=entries)["areas"][0]["stages"][2]
        self.assertEqual(
            (box["lesson"], box["state"], box["link_id"]), (3, "unavailable", None)
        )

    def test_finished_current_course_is_not_reported_as_never_started(self):
        finished = {("voca", f"5:{n}") for n in range(1, 9)}
        area = grade_learning_map(
            self.entries, finished, finished,
            {"voca": {"key": "5:8", "recorded_at": datetime(2026, 11, 23)}}, 2,
        )["areas"][0]
        self.assertEqual(area["learning_label"], "2학년 1과 · 인증완료")
        self.assertEqual(area["learning_caption"], "최근 학습")

    def test_current_certification_does_not_jump_back_to_old_partial_course(self):
        area = grade_learning_map(
            self.entries, {("voca", "5:1"), ("voca", "6:1")}, set(),
            {"voca": {"key": "6:1", "recorded_at": datetime(2026, 11, 23)}}, 2,
            {("voca", "voca:6")},
        )["areas"][0]
        self.assertEqual(area["learning_label"], "2학년 2과 · 인증완료")
        self.assertEqual(area["learning_caption"], "최근 학습")
