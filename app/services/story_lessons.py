"""Book pages, words, games and Bible verses of a Bible Story lesson.

The textbook wording lives in one data file that is not in Git; without it the
Story screens simply leave these parts out. Sentences always come from the
database, so an edited sentence, translation or recording shows here as well.
"""

import json
from functools import lru_cache
from pathlib import Path

from app.services.bible_images import story_visuals, text_digest

DATA = Path(__file__).resolve().parents[1] / "data/bible_story_lessons.json"


@lru_cache(maxsize=1)
def _lessons():
    try:
        data = json.loads(DATA.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    if data.get("version") != 1:
        raise ValueError("Unsupported Bible Story lessons")
    return data["chapters"]


def lesson_content(chapter):
    """This chapter's part of the book, or None when the title is another story's."""
    content = _lessons().get(f"{chapter.grade}:{chapter.order}")
    if content and text_digest(content["title"]) == text_digest(chapter.title):
        return content
    return None


def _sentences(stories, content):
    lines = [
        {"english": story.english_text, "korean": story.korean_text or "",
         "audio": story.audio_filename, "story": story}
        for story in stories
    ]
    # Sentences the book has after the last one in the database: read, never examined.
    for number, english, korean in content.get("more", []):
        if number == len(lines) + 1:
            lines.append({"english": english, "korean": korean, "audio": None, "story": None})
    for number, line in enumerate(lines, start=1):
        line["key"] = number in content["key"]
    return lines


def book_pages(chapter, stories, content):
    """The book's spreads: pictures, and paragraphs of sentences."""
    lines, pages, start = _sentences(stories, content), [], 0
    for lengths in content["pages"]:
        paragraphs = []
        for length in lengths:
            paragraphs.append(lines[start:start + length])
            start += length
        pages.append({"paragraphs": paragraphs})
    if lines[start:]:  # sentences added to the database after the book was split
        pages[-1]["paragraphs"].append(lines[start:])
    for page in pages:
        page["paragraphs"] = [part for part in page["paragraphs"] if part]
        pictures = {}
        for line in (line for part in page["paragraphs"] for line in part if line["story"]):
            for visual in story_visuals(
                chapter.grade, chapter.order, line["story"].order, line["english"]
            ):
                pictures.setdefault(visual["path"], visual)
        page["visuals"] = list(pictures.values())
    return [page for page in pages if page["paragraphs"]]


def _meaning(word, words):
    """A word of the letter grid may be one part of a phrase such as 'fall asleep'."""
    def letters(text):
        return "".join(ch for ch in text.upper() if ch.isalpha())

    return next((korean for english, korean in words if letters(english) == word), None) or next(
        (korean for english, korean in words if word in english.upper().split()), "")


def lesson_game(stories, content):
    """Word search for grades 1-2, quiz for grades 3-6. Practice only: nothing is saved."""
    if content.get("grid"):
        return {
            "kind": "puzzle", "name": "낱말 찾기", "grid": content["grid"],
            "find": [[word, _meaning(word, content["words"])] for word in content["find"]],
            "summary": f"글자판에서 낱말 {len(content['find'])}개",
        }
    lines = _sentences(stories, content)
    questions = [
        {**{key: value for key, value in item.items() if key != "at"},
         **({"clues": [[lines[number - 1]["english"], lines[number - 1]["korean"]]
                       for number in item["at"] if number <= len(lines)]} if "at" in item else {})}
        for item in content.get("quiz", [])
    ]
    if not questions:
        return None
    return {"kind": "quiz", "name": "퀴즈", "quiz": questions, "summary": f"문제 {len(questions)}개"}
