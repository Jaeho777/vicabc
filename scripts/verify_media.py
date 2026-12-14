"""Read-only integrity check of packaged audio and Bible illustrations."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(path, expected):
    target = (ROOT / 'app/static' / path).resolve()
    if not target.is_relative_to((ROOT / 'app/static').resolve()):
        raise ValueError('Media path escapes static directory')
    if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
        raise ValueError('Media checksum mismatch: ' + path)


def main():
    audio = json.loads((ROOT / 'app/data/voca_audio.json').read_text())
    records = [*audio['words'].values(), audio['preview']]
    for entry in records:
        verify(entry['path'], entry['sha256'])
    bible = json.loads((ROOT / 'app/data/bible_story_images.json').read_text())
    # Use the importer's actual manifest format, never infer pictures by name.
    images = bible['assets']
    for entry in images:
        verify(entry['path'], entry['sha256'])
    print(json.dumps({'audio_files': len(records), 'bible_images': len(images), 'integrity': 'ok'}))


if __name__ == '__main__':
    main()
