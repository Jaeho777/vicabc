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
    archive = ROOT / 'app/data/archive/voca_audio_recorded_20261214.json'
    if hashlib.sha256(archive.read_bytes()).hexdigest() != 'e581302c054d31fa48933950f3f5f4a33c8e2a751d5af84a3fc5fc8e9bd401b8':
        raise ValueError('Human-recording rollback manifest changed')
    historical = json.loads(archive.read_text())
    sources = json.loads((ROOT / 'app/data/voca_recorded_sources.json').read_text())['words']
    licenses = json.loads((ROOT / 'app/data/voca_recording_licenses.json').read_text())
    if (audio.get('voice') != 'en-US-Neural2-F' or audio.get('playback_rate') != 1
            or audio.get('audio_config', {}).get('speakingRate') != .94
            or len(audio['words']) != 800 or set(audio['words']) != set(sources)):
        raise ValueError('The full vocabulary must use the approved Google voice and pacing')
    records = [*audio['words'].values(), audio['preview']]
    for entry in records:
        if not entry['path'].startswith('audio/voca/google-neural2-v1/') or 'recording' in entry:
            raise ValueError('Unexpected Google asset or false human-recording attribution')
        verify(entry['path'], entry['sha256'])
    for word, entry in audio['words'].items():
        if entry['input_text'] != word:
            raise ValueError('Vocabulary input differs from the mapped word')
    pilot = json.loads((ROOT / 'app/static/audio/voca/google-neural2-preview-20261215-v1/preview.json').read_text())
    for entry in pilot['samples']:
        if audio['words'][entry['word']]['sha256'] != entry['sha256']:
            raise ValueError('Approved pronunciation sample changed')
    for entry in [*historical['words'].values(), historical['preview']]:
        credit = entry.get('recording', {})
        license_info = licenses.get(credit.get('license'), {})
        if not credit.get('source_sha256') or not license_info or license_info['url'] != credit.get('license_url'):
            raise ValueError('Missing or inconsistent recording attribution')
        verify(entry['path'], entry['sha256'])
    for word, entry in historical['words'].items():
        if entry['recording']['source_sha256'] != sources[word]['source_sha256']:
            raise ValueError('Recording source mismatch: ' + word)
    bible = json.loads((ROOT / 'app/data/bible_story_images.json').read_text())
    # Use the importer's actual manifest format, never infer pictures by name.
    images = bible['assets']
    for entry in images:
        verify(entry['path'], entry['sha256'])
    print(json.dumps({'audio_records': len(records), 'google_vocabulary_words': len(audio['words']),
                      'unique_audio_files': len({entry['path'] for entry in records}),
                      'archived_human_vocabulary_words': len(historical['words']),
                      'bible_images': len(images), 'integrity': 'ok'}))


if __name__ == '__main__':
    main()
