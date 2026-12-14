"""Import hash-pinned, CC0 human recordings offline; never touches a database.

Download the originals listed in app/data/voca_recorded_sources.json into a
private input folder first. Only reviewed words are replaced; other words and
the preview remain byte-identical. Build-only requirements are separate.
"""
import argparse
import hashlib
import io
import json
from pathlib import Path

PREFIX = 'audio/voca/recorded-cc0-v1/'


def build(source_directory, root):
    import lameenc
    import numpy as np
    import soundfile as sf

    sources = json.loads((root / 'app/data/voca_recorded_sources.json').read_text())['words']
    manifest_path = root / 'app/data/voca_audio.json'
    manifest = json.loads(manifest_path.read_text())
    if not set(sources).issubset(manifest['words']):
        raise ValueError('Recording must refer to an existing vocabulary word')
    replacements = {}
    for word, source in sources.items():
        name = source['input_filename']
        if Path(name).name != name or source['license'] != 'CC0-1.0':
            raise ValueError('Only the pinned CC0 recording inputs are allowed')
        original = (source_directory / name).read_bytes()
        if hashlib.sha256(original).hexdigest() != source['source_sha256']:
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
        relative = PREFIX + checksum[:24] + '.mp3'
        target = root / 'app/static' / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and target.read_bytes() != blob:
            raise ValueError('Refusing to overwrite an immutable asset')
        if not target.exists():
            target.write_bytes(blob)
        recording = {k: v for k, v in source.items() if k != 'input_filename'}
        recording['changes'] = 'Converted original WAV to mono MP3 (128 kbps); no added leading silence.'
        replacements[word] = {
            'path': relative, 'sha256': checksum, 'bytes': len(blob),
            'duration': round(len(decoded) / output_rate, 3), 'rms': round(rms, 6),
            'recording': recording,
        }
    # The manifest is written only after every input and output was validated.
    manifest['words'].update(replacements)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    print(json.dumps({'replaced_words': sorted(replacements), 'records': replacements}, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source-directory', required=True, type=Path)
    parser.add_argument('--output-root', type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    build(args.source_directory, args.output_root)
