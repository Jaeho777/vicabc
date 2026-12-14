"""11/19 rule: VOCA/Village four units per grade; Bible keeps actual chapters."""

import re

from app.services.learning_map import build_learning_map
from app.services.village_curriculum import VILLAGE_SEMESTER_MAP

GRADES = tuple(range(1, 7))
UNIT_PLACEMENT = {
    number: (grade, semester)
    for (grade, semester), numbers in VILLAGE_SEMESTER_MAP.items()
    for number in numbers
}


def unit_numbers(grade, semester=None):
    """Confirmed VOCA/Village mapping; never divide Bible chapters by four."""
    if grade not in (1, 2, 3, 4) or semester not in (None, 1, 2):
        raise ValueError("VOCA 학년은 1~4, 학기는 1~2만 선택할 수 있습니다.")
    if semester is not None:
        return VILLAGE_SEMESTER_MAP[(grade, semester)]
    return VILLAGE_SEMESTER_MAP[(grade, 1)] + VILLAGE_SEMESTER_MAP[(grade, 2)]


def curriculum_entry(entry):
    """Enrich a copy; never rewrite saved scope identities or student history."""
    result = dict(entry)
    if entry["domain"] in ("voca", "village"):
        number = entry.get("curriculum_number")
        if number is None:
            match = re.match(r"^Village\s+(\d+)\b", entry["stage"], re.IGNORECASE)
            number = int(match.group(1)) if match else None
        valid = (
            isinstance(number, int)
            and not isinstance(number, bool)
            and number in UNIT_PLACEMENT
        )
        if valid:
            result["curriculum_number"] = number
            grade, semester = UNIT_PLACEMENT[number]
            result.update(grade=grade, semester=semester)
            if entry["domain"] == "village":
                result.setdefault("stage_key", f"village:{number}")
        else:
            result.update(grade=None, semester=None)
    return result


def entries_for_grade(entries, grade):
    if grade is not None and grade not in GRADES:
        raise ValueError("학년은 1~6학년을 선택해주세요.")
    selected = []
    for entry in map(curriculum_entry, entries):
        if entry.get("grade") in GRADES and (grade is None or entry["grade"] == grade):
            selected.append(entry)
    return selected


def grade_learning_map(
    entries, studied, completions, positions, grade, certifications=None,
    village_grade=None,
):
    """Select Village independently without changing saved scope or other areas."""
    if village_grade is not None and (
        isinstance(village_grade, bool) or village_grade not in (1, 2, 3, 4)
    ):
        raise ValueError("Village 학년은 1~4학년을 선택해주세요.")
    selected_entries = entries_for_grade(entries, grade)
    if village_grade is not None:
        selected_entries = [e for e in selected_entries if e["domain"] != "village"]
        selected_entries.extend(
            e for e in entries_for_grade(entries, village_grade)
            if e["domain"] == "village"
        )
    report = build_learning_map(selected_entries, studied, completions, positions)
    for area in report["areas"]:
        viewed = area["domain"] == "village"
        area_grade = village_grade if viewed and village_grade is not None else grade
        count = area["attempted"] if viewed else sum(s["done"] for s in area["stages"])
        missing = []
        if area["domain"] in ("voca", "village") and area_grade in (1, 2, 3, 4):
            present = {s["number"] for s in area["stages"]}
            missing = sorted(set(unit_numbers(area_grade)) - present)
        area.update(
            grade=area_grade,
            progress_count=count,
            progress_label="열람" if viewed else "완료",
            metric_label="열람률" if viewed else "완료율",
            item_label={"voca": "단어", "village": "레슨", "story": "문장"}[
                area["domain"]
            ],
            scope_label="전체 과정" if area_grade is None else f"{area_grade}학년",
            missing_units=missing,
            expected_stages=len(area["stages"]) + len(missing),
            covered_stages=sum(
                (s["attempted"] if viewed else s["done"]) == s["total"]
                for s in area["stages"]
            ),
            percent=(
                round(100 * count / area["total"], 1)
                if area["total"] and not missing
                else None
            ),
        )
        _course_boxes(area, area_grade, missing, certifications or set())
    # Unlike scopes and Village's view-only metric are not one completion %.
    report.update(grade=grade, percent=None)
    return report


def _course_boxes(area, grade, missing, certifications):
    stages = area["stages"]
    for number in missing:
        stages.append(
            {
                "number": number,
                "key": f"missing:{number}",
                "title": "과정 미등록",
                "grade": grade,
                "total": 0,
                "attempted": 0,
                "done": None,
                "current": False,
            }
        )
    stages.sort(
        key=lambda stage: (
            stage.get("semester") or 1 if area["domain"] == "story" else 1,
            stage["number"],
        )
    )
    for index, stage in enumerate(stages, start=1):
        actual_grade = stage.get("grade") or grade
        lesson = (
            ((stage["number"] - 1) % 4 + 1)
            if area["domain"] != "story"
            else stage["number"]
        )
        stage["lesson"] = lesson
        stage["label"] = (
            f"{actual_grade}학년 {lesson}과" if actual_grade else f"{lesson}과"
        )
        pieces = str(stage["key"]).split(":")
        stage["link_id"] = (
            int(pieces[-1]) if pieces[-1].isdigit() and pieces[0] != "missing" else None
        )
        if (area["domain"], stage["key"]) in certifications:
            state = "certified"
        elif not stage["total"]:
            state = "unavailable"
        elif (
            stage["attempted"] if area["domain"] == "village" else stage["done"]
        ) == stage["total"]:
            state = "viewed" if area["domain"] == "village" else "complete"
        else:
            state = "learning" if stage["attempted"] else "not-started"
        stage["state"] = state
        stage["state_label"] = {
            "certified": "인증완료",
            "complete": "인증완료",
            "viewed": "인증완료",
            "learning": "학습중",
            "not-started": "학습 전",
            "unavailable": "미등록",
        }[state]
    # Display terminology is unified; original source states stay distinct.
    certified = [s for s in stages if s["state"] in ("certified", "complete", "viewed")]
    # The last recorded course remains the current location even when its last
    # question completed it. Do not jump back to an older unfinished course.
    active = next((s for s in stages if s["current"]), None)
    learning = [s for s in stages if s["state"] == "learning"]
    if active is None and learning:
        active = learning[0]
    area["certification_label"] = certified[-1]["label"] if certified else "기록 없음"
    area["learning_caption"] = (
        "학습중" if active and active["state"] == "learning"
        else "최근 학습" if active else "학습 상태"
    )
    area["learning_label"] = (
        active["label"]
        + (
            f" · {active['state_label']}"
            if active["state"] in ("complete", "certified", "viewed")
            else ""
        )
        if active
        else (
            "인증완료"
            if stages
            and all(s["state"] in ("complete", "certified", "viewed") for s in stages)
            else (
                "다음 과 학습 전"
                if any(s["state"] in ("complete", "certified", "viewed") for s in stages)
                else "학습 전"
            )
        )
    )


def default_grade(user):
    return (
        user.grade
        if user.grade in GRADES and user.education_level in (None, "", "초등")
        else None
    )
