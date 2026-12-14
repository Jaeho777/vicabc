"""Immutable pronunciations shared across operating systems and browsers."""
import json
import unicodedata
from functools import lru_cache
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "data/voca_audio.json"


@lru_cache(maxsize=1)
def audio_manifest():
    try:
        return json.loads(MANIFEST.read_text())
    except FileNotFoundError:
        return {"words": {}, "preview": {}}


def voca_audio_path(word):
    key = " ".join(unicodedata.normalize("NFKC", word or "").strip().casefold().split())
    return audio_manifest()["words"].get(key, {}).get("path")


def voca_preview_path():
    return audio_manifest()["preview"].get("path")
