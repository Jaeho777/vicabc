"""Immutable pronunciations shared across operating systems and browsers."""
import json
import unicodedata
from functools import lru_cache
from pathlib import Path

MANIFEST = Path(__file__).resolve().parents[1] / "data/voca_audio.json"
LICENSES = Path(__file__).resolve().parents[1] / 'data/voca_recording_licenses.json'


@lru_cache(maxsize=1)
def recording_licenses():
    return json.loads(LICENSES.read_text())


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


def voca_playback_rate():
    """Do not slow already-paced Neural2 audio a second time; support rollback."""
    rate = audio_manifest().get('playback_rate', .94)
    return rate if type(rate) in (int, float) and .5 <= rate <= 1.5 else .94


def voca_audio_credit(word):
    key = " ".join(unicodedata.normalize("NFKC", word or "").strip().casefold().split())
    credit = audio_manifest()['words'].get(key, {}).get('recording')
    if not isinstance(credit, dict):
        return None
    license_info = recording_licenses().get(credit.get('license'))
    if not license_info or license_info['url'] != credit.get('license_url'):
        return None
    if not str(credit.get('source_url', '')).startswith('https://commons.wikimedia.org/wiki/File:'):
        return None
    return {'creator': credit.get('creator', ''), 'source_url': credit['source_url'],
            'title': credit.get('title', key), 'license_label': license_info['label'],
            'license_url': license_info['url']}
