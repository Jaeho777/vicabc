"""Names and pictures of the lessons, shared by the home, VOCA and Village screens."""

import re
from datetime import datetime
from functools import lru_cache
from pathlib import Path

from app.services.grade_curriculum import UNIT_PLACEMENT
from app.services.village_content import get_village
from app.services.village_curriculum import get_village_number

# One picture and one face per lesson place, in Village number order.
PICTURES = (
    "school", "plan", "hospital", "family", "friend", "job", "bag", "fruit",
    "dinner", "hot", "lion", "travel", "tree", "bus", "soccer", "paint",
)
FACES = (
    "school", "stationery", "hospital", "family", "friend", "people", "store", "fruitshop",
    "restaurant", "cafe", "zoo", "travel", "nature", "transport", "sports", "art",
)
# People who talk to the student; other places show the place itself.
PARTNERS = {4: "mother"}
PARTS_OF_SPEECH = {"명": "명사", "동": "동사", "형": "형용사", "부": "부사", "전": "전치사"}
IMAGES = Path(__file__).resolve().parents[1] / "static/site/img"


def lesson_info(number, place=None):
    """'3학년 3과 동물원' in parts; None when the number is not in the curriculum."""
    village = get_village(number) if number in UNIT_PLACEMENT else None
    if not village:
        return None
    grade, _ = UNIT_PLACEMENT[number]
    order = (number - 1) % 4 + 1
    place = place or village["theme_ko"]
    return {
        "number": number, "grade": grade, "order": order, "place": place,
        "name": f"{grade}학년 {order}과 {place}", "short": f"{order}과 {place}",
        "english": village["theme_en"], "picture": PICTURES[number - 1],
        "face": FACES[number - 1], "partner": PARTNERS.get(number, PICTURES[number - 1]),
    }


def level_info(level):
    """The same for a VOCA course, which may be one of the older courses."""
    if level.category == "VOCA":
        number = get_village_number(level)
        # The course's own place name: Village calls number 14 something else.
        place = re.sub(r"^Village\s+\d+\s*", "", level.name).strip()
        info = lesson_info(number, place)
        if info:
            return info
    parts = level.name.replace("-G", "-").split("-")
    name = f"{parts[0]}-{parts[1]} {parts[2]}" if len(parts) >= 3 else level.name
    return {
        "number": None, "grade": None, "order": None, "place": name, "name": name,
        "short": name, "english": "", "picture": "book", "face": "man",
    }


@lru_cache(maxsize=1)
def _pictures():
    return {path.name[:-len("-256.webp")] for path in IMAGES.glob("*-256.webp")}


def word_picture(word):
    """A picture that shows exactly this word, or None."""
    name = (word or "").strip().lower()
    return name if name in _pictures() else None


def part_of_speech(value):
    return PARTS_OF_SPEECH.get(value, value or "")


def short_date(day):
    """'12월 29일', with the year only when it is not this year."""
    if not day:
        return ""
    text = f"{day.month}월 {day.day}일"
    return text if day.year == datetime.now().year else f"{day.year}년 {text}"
