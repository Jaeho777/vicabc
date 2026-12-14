"""Import hash-pinned, freely licensed human recordings offline.

Download the originals listed in app/data/voca_recorded_sources.json into a
private input folder first. The complete 800-word inventory is required, so a
partial fix cannot silently leave old synthesized audio in production. There
is no database access. Build-only requirements are separate.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path

from fetch_voca_recordings import original_matches, validate_source

PREFIX = 'audio/voca/recorded-v2/'


def catalog_html(manifest, licenses):
    records = []
    for word, entry in sorted(manifest['words'].items()):
        credit = entry['recording']
        license_info = licenses[credit['license']]
        records.append({'word': word, 'path': '/static/' + entry['path'],
                        'creator': credit['creator'], 'title': credit['title'],
                        'source_url': credit['source_url'], 'license_url': license_info['url'],
                        'license_label': license_info['label']})
    # Escaping '<' prevents a source title from closing the script element.
    serialized = json.dumps(records, ensure_ascii=True).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    template = Path(__file__).parent / 'templates/voca_recordings_catalog.html'
    return template.read_text().replace('__RECORDINGS_JSON__', serialized)


def build(source_directory, root):
    sources = json.loads((root / 'app/data/voca_recorded_sources.json').read_text())['words']
    licenses = json.loads((root / 'app/data/voca_recording_licenses.json').read_text())
    manifest_path = root / 'app/data/voca_audio.json'
    manifest = json.loads(manifest_path.read_text())
    if set(sources) != set(manifest['words']):
        raise ValueError('Every vocabulary word must have a pinned human recording')
    for word, source in sources.items():
        if source.get('word') != word:
            raise ValueError('Source word does not match vocabulary key')
        validate_source(source, licenses)
        original = (source_directory / source['input_filename']).read_bytes()
        if not original_matches(original, source):
            raise ValueError('Original recording hash mismatch: ' + word)
    import lameenc
    import numpy as np
    import soundfile as sf

    replacements = {}
    for word, source in sources.items():
        validate_source(source, licenses)
        name = source['input_filename']
        original = (source_directory / name).read_bytes()
        if not original_matches(original, source):
            raise ValueError('Original recording hash mismatch: ' + word)
        audio, rate = sf.read(io.BytesIO(original), dtype='float32')
        if audio.ndim == 2:
            audio = audio.mean(axis=1)
        if not (0.15 <= len(audio) / rate <= 12 and np.isfinite(audio).all()):
            raise ValueError('Invalid recording: ' + word)
        encoder = lameenc.Encoder()
        encoder.set_bit_rate(128)
        encoder.set_in_sample_rate(rate)
        encoder.set_channels(1)
        encoder.set_quality(2)
        # No added leading silence, generated speech, pitch shift or phoneme cut.
        pcm = np.int16(np.clip(audio, -1, 1) * 32767)
        blob = encoder.encode(pcm.tobytes()) + encoder.flush()
        decoded, output_rate = sf.read(io.BytesIO(blob), dtype='float32')
        rms = float(np.sqrt(np.mean(decoded ** 2)))
        if rms < 0.002:
            raise ValueError('Silent recording: ' + word)
        checksum = hashlib.sha256(blob).hexdigest()
        # Keep existing identical recordings, including the user-approved pair.
        existing = manifest['words'][word]
        approved = (existing.get('recording')
                    and existing['recording']['source_sha256'] == source['source_sha256']
                    and existing['sha256'] == checksum)
        relative = existing['path'] if approved else PREFIX + checksum[:24] + '.mp3'
        target = root / 'app/static' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != blob:
            raise ValueError('Refusing to overwrite an immutable asset')
        if not target.exists():
            target.write_bytes(blob)
        recording = {k: v for k, v in source.items() if k != 'input_filename'}
        recording['changes'] = 'Converted original recording to mono MP3 (128 kbps); no added leading silence or speech synthesis.'
        replacements[word] = {
            'path': relative, 'sha256': checksum, 'bytes': len(blob),
            'duration': round(len(decoded) / output_rate, 3), 'rms': round(rms, 6),
            'recording': recording,
        }
    # The manifest is written only after every input and output was validated.
    manifest['version'] = 2
    manifest['voice'] = 'human-recordings'
    manifest.pop('model_sha256', None)
    manifest.pop('voices_sha256', None)
    manifest['words'] = dict(sorted(replacements.items()))
    # A real "hello" recording replaces the old synthesized voice preview too.
    manifest['preview'] = dict(replacements['hello'], text='hello')
    catalog = root / 'app/static' / PREFIX / 'credits.html'
    catalog.parent.mkdir(parents=True, exist_ok=True)
    catalog.write_text(catalog_html(manifest, licenses))
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'recorded_words': len(replacements), 'synthetic_words': 0,
                      'preview': 'hello', 'database_access': False}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-directory', required=True, type=Path)
    parser.add_argument('--output-root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    build(args.source_directory, args.output_root)
