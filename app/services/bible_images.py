"""Verified PPTX illustrations by curriculum position, never by database ID."""

import hashlib
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path, PurePosixPath

MANIFEST = Path(__file__).resolve().parents[1] / "data/bible_story_images.json"
ASSET_PREFIX = "images/biblestory/pptx-20261208/"


def text_digest(value):
    normalized = re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", value or "").casefold())
    return hashlib.sha256(normalized.encode()).hexdigest()


@lru_cache(maxsize=1)
def image_manifest():
    try:
        data = json.loads(MANIFEST.read_text())
    except FileNotFoundError:
        return {"chapters": {}, "stories": {}}
    if data.get("version") != 1 or data.get("normalization") != "nfkc-ascii-alnum-v1":
        raise ValueError("Unsupported Bible illustration manifest")
    return data


def safe_image_path(path):
    return isinstance(path, str) and path.startswith(ASSET_PREFIX) and ".." not in PurePosixPath(path).parts


def chapter_cover(grade, chapter_order):
    path = image_manifest()["chapters"].get(f"{grade}:{chapter_order}")
    return path if safe_image_path(path) else None


def story_pictures(grade, chapter_order, story_order, english_text):
    entry = image_manifest()["stories"].get(f"{grade}:{chapter_order}:{story_order}")
    if not entry or entry["text_sha256"] != text_digest(english_text):
        return []  # New/edited sentences must be remapped, not given unrelated art.
    paths = entry.get("images", [])
    return paths if paths and all(safe_image_path(path) for path in paths) else []


def crop_layout(crop, width, height):
    """DrawingML percentages, expressed as numeric CSS geometry, never raw CSS."""
    if not isinstance(crop, dict) or set(crop) - {"l", "t", "r", "b"}:
        raise ValueError("Invalid illustration crop")
    values = [crop.get(key, 0) for key in ("l", "t", "r", "b")]
    if any(type(value) is not int or not 0 <= value < 100000 for value in values):
        raise ValueError("Invalid illustration crop percentage")
    if any(type(value) is not int or value <= 0 for value in (width, height)):
        raise ValueError("Invalid illustration dimensions")
    left, top, right, bottom = values
    visible_width, visible_height = 100000 - left - right, 100000 - top - bottom
    if visible_width <= 0 or visible_height <= 0:
        raise ValueError("Empty illustration crop")
    return {
        "aspect_ratio": width * visible_width / (height * visible_height),
        "width": 10000000 / visible_width, "height": 10000000 / visible_height,
        "left": -100 * left / visible_width, "top": -100 * top / visible_height,
    }


def story_visuals(grade, chapter_order, story_order, english_text):
    paths = story_pictures(grade, chapter_order, story_order, english_text)
    if not paths:
        return []
    manifest = image_manifest()
    entry = manifest["stories"][f"{grade}:{chapter_order}:{story_order}"]
    assets = {asset["path"]: asset for asset in manifest.get("assets", [])}
    visuals = []
    for path in paths:
        crop = entry.get("image_crops", {}).get(path)
        layout = None
        if crop:
            asset = assets[path]
            layout = crop_layout(crop, asset["width"], asset["height"])
        visuals.append({"path": path, "crop": layout})
    return visuals
