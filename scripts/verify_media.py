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
    sources = json.loads((ROOT / 'app/data/voca_recorded_sources.json').read_text())['words']
    licenses = json.loads((ROOT / 'app/data/voca_recording_licenses.json').read_text())
    if audio.get('voice') != 'human-recordings' or set(audio['words']) != set(sources):
        raise ValueError('The full vocabulary must use pinned human recordings')
    records = [*audio['words'].values(), audio['preview']]
    for entry in records:
        credit = entry.get('recording', {})
        license_info = licenses.get(credit.get('license'), {})
        if not credit.get('source_sha256') or not license_info or license_info['url'] != credit.get('license_url'):
            raise ValueError('Missing or inconsistent recording attribution')
        verify(entry['path'], entry['sha256'])
    for word, entry in audio['words'].items():
        if entry['recording']['source_sha256'] != sources[word]['source_sha256']:
            raise ValueError('Recording source mismatch: ' + word)
    bible = json.loads((ROOT / 'app/data/bible_story_images.json').read_text())
    # Use the importer's actual manifest format, never infer pictures by name.
    images = bible['assets']
    for entry in images:
        verify(entry['path'], entry['sha256'])
    print(json.dumps({'audio_records': len(records), 'human_vocabulary_words': len(audio['words']),
                      'unique_audio_files': len({entry['path'] for entry in records}),
                      'synthetic_vocabulary_words': 0, 'bible_images': len(images), 'integrity': 'ok'}))


if __name__ == '__main__':
    main()
