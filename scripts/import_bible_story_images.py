#!/usr/bin/env python3
"""Build immutable Bible illustrations from supplied PPTX files, without DB writes.

Requires Pillow for lossless PNG-to-WebP conversion at build time only.
The inventory JSON must contain chapters and stories exported read-only.
"""

import argparse
import hashlib
import io
import json
import posixpath
import re
import unicodedata
from pathlib import Path
from xml.etree import ElementTree as ET
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
NS = {
    "a": "http://schemas.openxmlformats.org/drawingml/2006/main",
    "p": "http://schemas.openxmlformats.org/presentationml/2006/main",
    "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
}
ASSET_DIRECTORY = "images/biblestory/pptx-20261208"
CORRECTIONS = ROOT / "app/data/bible_story_corrections.json"


def normalized_text(value):
    return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKC", value).casefold())


def text_digest(value):
    return hashlib.sha256(normalized_text(value).encode()).hexdigest()


def visible_pictures(pictures):
    """Remove superseded overlapping illustrations, retaining side-by-side art."""
    visible = []
    for index, picture in enumerate(pictures):
        x, y, width, height = picture["rectangle"]
        covered = False
        for later in pictures[index + 1:]:
            lx, ly, lw, lh = later["rectangle"]
            overlap = max(0, min(x + width, lx + lw) - max(x, lx)) * max(
                0, min(y + height, ly + lh) - max(y, ly)
            )
            if overlap / min(width * height, lw * lh) >= 0.85:
                covered = True
                break
        if not covered:
            visible.append(picture)
    return sorted(visible, key=lambda p: (p["rectangle"][0], p["rectangle"][1]))


def read_slides(data):
    with ZipFile(io.BytesIO(data)) as deck:
        presentation = ET.fromstring(deck.read("ppt/presentation.xml"))
        size = presentation.find("p:sldSz", NS)
        area = int(size.get("cx")) * int(size.get("cy"))
        relationships = {r.get("Id"): r.get("Target") for r in ET.fromstring(
            deck.read("ppt/_rels/presentation.xml.rels")
        )}
        slides, chapter = [], None
        for number, slide_id in enumerate(presentation.findall("p:sldIdLst/p:sldId", NS), 1):
            name = posixpath.normpath(posixpath.join("ppt", relationships[slide_id.get("{" + NS["r"] + "}id")]))
            slide = ET.fromstring(deck.read(name))
            text = ["".join(t.itertext()).strip() for t in slide.findall(".//a:t", NS)]
            headings = [re.match(r"^(\d+)\.\s+(.+)", t) for t in text]
            headings = [h for h in headings if h]
            if headings:
                chapter = int(headings[0][1])
            if chapter is None:
                continue  # Title page is not a lesson illustration.
            relname = posixpath.join(posixpath.dirname(name), "_rels", posixpath.basename(name) + ".rels")
            rels = {r.get("Id"): r for r in ET.fromstring(deck.read(relname))}
            pictures = []
            for picture in slide.findall(".//p:pic", NS):
                properties = picture.find("p:nvPicPr/p:cNvPr", NS)
                if properties is not None and properties.get("hidden") in ("1", "true"):
                    continue
                transform = picture.find("p:spPr/a:xfrm", NS)
                if transform is None:
                    continue
                offset, extent = transform.find("a:off", NS), transform.find("a:ext", NS)
                rectangle = [int(offset.get("x")), int(offset.get("y")), int(extent.get("cx")), int(extent.get("cy"))]
                if rectangle[2] * rectangle[3] < area * 0.03:
                    continue  # Small bullet/audio icons, not teaching illustrations.
                blip = picture.find(".//a:blip", NS)
                relation = rels.get(blip.get("{" + NS["r"] + "}embed")) if blip is not None else None
                if relation is None or relation.get("TargetMode") == "External":
                    continue
                media = posixpath.normpath(posixpath.join(posixpath.dirname(name), relation.get("Target")))
                if not media.startswith("ppt/media/") or Path(media).suffix.lower() not in (".png", ".jpg", ".jpeg"):
                    raise ValueError("Unexpected illustration media")
                blob = deck.read(media)
                source_crop = picture.find("p:blipFill/a:srcRect", NS)
                crop = {key: int(value) for key, value in source_crop.attrib.items() if int(value)} if source_crop is not None else {}
                if (set(crop) - {"l", "t", "r", "b"}
                    or any(not 0 <= value < 100000 for value in crop.values())
                    or crop.get("l", 0) + crop.get("r", 0) >= 100000
                    or crop.get("t", 0) + crop.get("b", 0) >= 100000):
                    raise ValueError("Unsupported source illustration crop")
                pictures.append({"media": media, "rectangle": rectangle, "blob": blob,
                                 "source_sha256": hashlib.sha256(blob).hexdigest(), "crop": crop})
            visible = visible_pictures(pictures)
            if not visible:
                continue  # Closing/decorative pages cannot be matched to a story.
            slides.append({"number": number, "chapter": chapter, "text": normalized_text(" ".join(text)), "pictures": visible})
        return slides


def write_asset(picture, static_root, assets):
    from PIL import Image

    source_hash = picture["source_sha256"]
    if source_hash in assets:
        return assets[source_hash]
    with Image.open(io.BytesIO(picture["blob"])) as source:
        if source.width * source.height > 20_000_000:
            raise ValueError("Illustration exceeds pixel limit")
        if source.format == "JPEG":
            extension, blob = ".jpg", picture["blob"]
        elif source.format == "PNG":
            buffer = io.BytesIO()
            source.save(buffer, format="WEBP", lossless=True, method=3)
            blob, extension = buffer.getvalue(), ".webp"
            # Verify every converted pixel; no generated/repainted pictures.
            with Image.open(io.BytesIO(blob)) as converted:
                if source.convert("RGBA").tobytes() != converted.convert("RGBA").tobytes():
                    raise ValueError("Lossless illustration check failed")
        else:
            raise ValueError("Unsupported illustration format")
        path = f"{ASSET_DIRECTORY}/{source_hash[:20]}{extension}"
        destination = static_root / path
        destination.parent.mkdir(parents=True, exist_ok=True)
        if destination.exists() and destination.read_bytes() != blob:
            raise ValueError("Immutable illustration asset changed")
        destination.write_bytes(blob)
        assets[source_hash] = {"path": path, "sha256": hashlib.sha256(blob).hexdigest(),
                               "source_sha256": source_hash, "width": source.width, "height": source.height}
    return assets[source_hash]


def reviewed_slide(key, digest, original, decks, corrections):
    """Only apply reviewed exceptions to the exact sentence and source artwork."""
    matches = [rule for rule in corrections["illustrations"] if key in rule["sentences"]]
    if not matches:
        return original, None
    if len(matches) != 1:
        raise ValueError("Duplicate illustration correction: " + key)
    rule = matches[0]
    if digest != rule["sentences"][key] or original["number"] != rule["expected_slide"]:
        raise ValueError("Illustration correction needs re-review: " + key)
    selected = next(s for s in decks[rule["source_grade"]] if s["number"] == rule["source_slide"])
    if [p["source_sha256"] for p in selected["pictures"]] != rule["source_images_sha256"]:
        raise ValueError("Reviewed source illustration changed: " + key)
    return selected, {"grade": rule["source_grade"], "slide": rule["source_slide"], "reason": rule["reason"]}


def build(archive_path, inventory_path, output_root, corrections_path=CORRECTIONS):
    inventory = json.loads(inventory_path.read_text())
    corrections = json.loads(corrections_path.read_text())
    if corrections.get("version") != 1:
        raise ValueError("Unsupported illustration corrections")
    chapters = {c["id"]: c for c in inventory["chapters"]}
    decks, source_hashes = {}, {}
    with ZipFile(archive_path) as archive:
        for entry in archive.infolist():
            if entry.filename.startswith("__MACOSX/") or not entry.filename.endswith(".pptx"):
                continue
            match = re.search(r"Grade\s+(\d+)", entry.filename)
            if not match or entry.file_size > 200_000_000:
                raise ValueError("Invalid source deck")
            grade = int(match[1])
            if grade in decks or grade not in range(1, 7):
                raise ValueError("Unexpected or duplicate grade")
            blob = archive.read(entry)
            decks[grade] = read_slides(blob)
            source_hashes[str(grade)] = hashlib.sha256(blob).hexdigest()
    if set(decks) != set(range(1, 7)):
        raise ValueError("All six grade decks are required")

    assets, stories, covers = {}, {}, {}
    for story in inventory["stories"]:
        chapter = chapters[story["chapter_id"]]
        if chapter["category"] != "초등":
            continue
        candidates = [slide for slide in decks[chapter["grade"]]
                      if slide["chapter"] == chapter["order"]
                      and normalized_text(story["english_text"]) in slide["text"]]
        if not normalized_text(story["english_text"]) or len(candidates) != 1:
            raise ValueError(f"Unmatched/ambiguous Bible sentence: {chapter['grade']}:{chapter['order']}:{story['order']}")
        slide = candidates[0]
        # Keep source artwork immutable, including superseded reviewed exceptions.
        for picture in slide["pictures"]:
            write_asset(picture, output_root / "app/static", assets)
        key = f"{chapter['grade']}:{chapter['order']}:{story['order']}"
        selected, review = reviewed_slide(key, text_digest(story["english_text"]), slide, decks, corrections)
        pictures = [write_asset(p, output_root / "app/static", assets) for p in selected["pictures"]]
        if key in stories:
            raise ValueError("Duplicate story position")
        stories[key] = {"text_sha256": text_digest(story["english_text"]), "slide": slide["number"],
                        "images": [p["path"] for p in pictures]}
        crops = {asset["path"]: picture["crop"] for asset, picture in zip(pictures, selected["pictures"]) if picture.get("crop")}
        if crops:
            stories[key]["image_crops"] = crops
        if review:
            stories[key]["reviewed_image_source"] = review
        if story["order"] == 1:
            covers[f"{chapter['grade']}:{chapter['order']}"] = pictures[0]["path"]
    if len(covers) != len(chapters):
        raise ValueError("Chapter cover coverage mismatch")
    expected_reviews = {key for rule in corrections["illustrations"] for key in rule["sentences"]}
    if not expected_reviews.issubset(stories):
        raise ValueError("Reviewed illustration sentences are missing")
    manifest = {"version": 1, "normalization": "nfkc-ascii-alnum-v1", "source_deck_sha256": source_hashes,
                "corrections_sha256": hashlib.sha256(corrections_path.read_bytes()).hexdigest(),
                "chapters": covers, "stories": stories, "assets": sorted(assets.values(), key=lambda a: a["path"])}
    target = output_root / "app/data/bible_story_images.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n")
    print(json.dumps({"matched_stories": len(stories), "chapters": len(covers), "images": len(assets),
                      "asset_bytes": sum((output_root / "app/static" / a["path"]).stat().st_size for a in assets.values())}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--inventory", type=Path, required=True)
    parser.add_argument("--output-root", type=Path, default=ROOT)
    parser.add_argument("--corrections", type=Path, default=CORRECTIONS)
    arguments = parser.parse_args()
    build(arguments.archive, arguments.inventory, arguments.output_root, arguments.corrections)
