"""Build a standalone listening pilot, NEVER replace the active VOCA manifest.

Apple Silicon/Python 3.12, requirements-tts-pilot.txt. Download the pinned MLX
model into a private directory first. No database or paid speech API is used.
"""
import argparse
import hashlib
import importlib.metadata
import io
import json
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'audio/voca/tts-pilot-20261214-v1'
MODEL_ID = 'mlx-community/Qwen3-TTS-12Hz-1.7B-CustomVoice-4bit'
REVISION = 'f35faf19b0cc2160865af64ecf0f22f83d335135'
MODEL_HASHES = {
    'model.safetensors': '45a5b5ccd3cc473b9d3890ea922937036b56b948e8bd8c678e725329abdd1d00',
    'speech_tokenizer/model.safetensors': '836b7b357f5ea43e889936a3709af68dfe3751881acefe4ecf0dbd30ba571258',
}
WORDS = ('class', 'school', 'sky', 'street', 'small', 'star', 'stop', 'speak',
         'sleep', 'spring', 'skate', 'study', 'book', 'apple', 'banana', 'three',
         'world', 'vegetable', 'mathematics', 'recreation')
VOICES = ('Aiden', 'Ryan')
TARGET_LUFS = -19.0
INSTRUCTION = 'Speak clearly and calmly in neutral American English.'
GENERATION = {'temperature': .9, 'top_p': 1.0, 'top_k': 50,
              'repetition_penalty': 1.05, 'max_tokens': 48}
# Standalone-word outliers flagged by the listening-pilot screen are regenerated
# with tracked seeds, not spelling tricks or edits to the curriculum words.
REVIEW_VARIANTS = {'sky/Aiden': 1, 'sky/Ryan': 1, 'star/Ryan': 1,
                   'book/Aiden': 2, 'book/Ryan': 2, 'speak/Ryan': 1, 'spring/Ryan': 1}
TEXT_OVERRIDES = {'book': 'Book.'}
REVIEW_NOTES = {'book': '자동 인식 결과가 일정하지 않아 추가 청취 확인이 필요합니다.'}


def file_hash(path):
    digest = hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def normalize_clip(audio, rate):
    """Match perceived level without editing phonemes or shifting pitch."""
    import numpy as np
    import pyloudnorm as pyln

    audio = np.asarray(audio, dtype=np.float32).reshape(-1)
    if not np.isfinite(audio).all() or not 0.3 <= len(audio) / rate <= 3.2:
        raise ValueError('Invalid generated speech length or signal')
    peak = float(np.max(np.abs(audio)))
    if peak < .005:
        raise ValueError('Silent generated speech')
    # Remove only near-digital edge silence, retaining context around consonants.
    active = np.flatnonzero(np.abs(audio) >= max(.0001, peak * .001))
    original_length = len(audio)
    start = max(0, int(active[0]) - int(.04 * rate))
    end = min(len(audio), int(active[-1]) + int(.08 * rate) + 1)
    audio = audio[start:end]
    block = .4 if len(audio) / rate >= .4 else .1
    meter = pyln.Meter(rate, block_size=block)
    level = float(meter.integrated_loudness(audio))
    if not np.isfinite(level):
        raise ValueError('Could not measure generated speech level')
    audio = limit_peaks(audio * 10 ** ((TARGET_LUFS - level) / 20), rate)
    return audio.astype(np.float32), {'removed_start_seconds': round(start / rate, 4),
                                    'removed_end_seconds': round((original_length - end) / rate, 4),
                                    'meter_block_seconds': block}


def limit_peaks(audio, rate):
    """Lookahead limiting, not hard clipping; compensate the filter delay."""
    import imageio_ffmpeg
    import numpy as np

    result = subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'error',
        '-f', 'f32le', '-ar', str(rate), '-ac', '1', '-i', 'pipe:0',
        '-af', 'alimiter=limit=0.70795:level=false:attack=5:release=50:latency=true',
        '-f', 'f32le', 'pipe:1',
    ], input=np.asarray(audio, dtype='<f4').tobytes(), stdout=subprocess.PIPE,
       stderr=subprocess.PIPE, check=True)
    limited = np.frombuffer(result.stdout, dtype='<f4').copy()
    if len(limited) != len(audio):
        raise ValueError('Limiter unexpectedly changed the audio duration')
    return limited


def encode_clip(audio, rate):
    import lameenc
    import numpy as np
    import pyloudnorm as pyln
    import soundfile as sf
    from scipy.signal import resample_poly

    # MP3 padding can change short-word loudness measurements. Close the loop
    # against the decoded final file, not just the original floating-point WAV.
    for _attempt in range(4):
        encoder = lameenc.Encoder()
        encoder.set_bit_rate(128)
        encoder.set_in_sample_rate(rate)
        encoder.set_channels(1)
        encoder.set_quality(2)
        blob = encoder.encode(np.int16(np.clip(audio, -1, 1) * 32767).tobytes()) + encoder.flush()
        decoded, output_rate = sf.read(io.BytesIO(blob), dtype='float32')
        meter = pyln.Meter(output_rate, block_size=.4 if len(decoded) / output_rate >= .4 else .1)
        level = float(meter.integrated_loudness(decoded))
        peak_db = float(20 * np.log10(max(1e-9, np.max(np.abs(resample_poly(decoded, 4, 1))))))
        if abs(level - TARGET_LUFS) <= .4 and peak_db <= -.8:
            break
        audio = limit_peaks(audio * 10 ** ((TARGET_LUFS - level) / 20), rate)
    if abs(level - TARGET_LUFS) > 1.0 or peak_db > -.8:
        raise ValueError('Encoded audio level is outside the pilot limits: ' + repr((level, peak_db)))
    return blob, {'duration': round(len(decoded) / output_rate, 3), 'lufs': round(level, 2),
                  'true_peak_db': round(peak_db, 2), 'rms': round(float(np.sqrt(np.mean(decoded ** 2))), 6)}


def write_immutable(path, blob):
    if path.exists() and path.read_bytes() != blob:
        raise ValueError('Refusing to overwrite an immutable pilot asset')
    if not path.exists():
        path.write_bytes(blob)


def render_preview(pilot):
    template = ROOT / 'scripts/templates/voca_tts_pilot.html'
    serialized = json.dumps(pilot, ensure_ascii=True).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return template.read_text().replace('__PILOT_JSON__', serialized)


def build(model_directory, raw_directory, root):
    import mlx.core as mx
    import numpy as np
    import soundfile as sf
    from mlx_audio.tts.utils import load_model

    if importlib.metadata.version('mlx-audio') != '0.6.10':
        raise ValueError('Use the pinned isolated build environment')
    for filename, expected in MODEL_HASHES.items():
        if file_hash(model_directory / filename) != expected:
            raise ValueError('Model weight hash mismatch: ' + filename)
    active_manifest = root / 'app/data/voca_audio.json'
    before = file_hash(active_manifest)
    active = json.loads(active_manifest.read_text())
    if not set(WORDS).issubset(active['words']):
        raise ValueError('Pilot words must already be in the curriculum')
    output = root / 'app/static' / PREFIX
    output.mkdir(parents=True, exist_ok=True)
    raw_directory.mkdir(parents=True, exist_ok=True)
    recipe = hashlib.sha256(json.dumps([REVISION, INSTRUCTION, GENERATION], sort_keys=True).encode()).hexdigest()
    raw_directory = raw_directory / recipe[:16]
    raw_directory.mkdir(exist_ok=True)
    model = load_model(model_directory)
    pilot = {'version': 1, 'status': 'listening-review-only', 'active_learning_audio_changed': False,
             'model': MODEL_ID, 'revision': REVISION, 'model_license': 'Apache-2.0',
             'runtime': 'mlx-audio 0.6.10', 'instruction': INSTRUCTION, 'voices': list(VOICES),
             'generation_options': GENERATION, 'recipe_sha256': recipe,
             'review_seed_variants': REVIEW_VARIANTS,
             'text_overrides': TEXT_OVERRIDES,
             'peak_processing': 'Lookahead limiter, -3 dBFS, delay compensated; final MP3 true-peak checked.',
             'playback_rate': .94, 'loudness_target_lufs': TARGET_LUFS, 'words': []}
    for index, word in enumerate(WORDS, 1):
        entry = {'word': word, 'current': '/static/' + active['words'][word]['path'], 'samples': {}}
        if word in REVIEW_NOTES:
            entry['review_note'] = REVIEW_NOTES[word]
        for voice in VOICES:
            variant = REVIEW_VARIANTS.get(word + '/' + voice, 0)
            synthesis_text = TEXT_OVERRIDES.get(word, word + '.')
            suffix = '-review' + str(variant) if variant else ''
            raw = raw_directory / (voice.lower() + '-' + word + suffix + '.wav')
            note = raw.with_suffix('.json')
            if raw.exists():
                audio, rate = sf.read(raw, dtype='float32')
                seed = json.loads(note.read_text())['seed']
            else:
                for attempt in range(4):
                    seed = int(hashlib.sha256((recipe + voice + word + str(attempt + variant * 4)).encode()).hexdigest()[:8], 16)
                    mx.random.seed(seed)
                    results = list(model.generate_custom_voice(
                        text=synthesis_text, speaker=voice, language='English', instruct=INSTRUCTION,
                        **GENERATION, verbose=False, stream=False,
                    ))
                    if len(results) != 1:
                        raise ValueError('Unexpected number of generated clips')
                    audio = np.asarray(results[0].audio, dtype=np.float32)
                    rate = results[0].sample_rate
                    if results[0].token_count < GENERATION['max_tokens'] and .3 <= len(audio) / rate <= 3.2:
                        break
                    print(json.dumps({'rejected_length': round(len(audio) / rate, 3), 'word': word, 'voice': voice, 'attempt': attempt}), flush=True)
                else:
                    raise ValueError('Could not generate a bounded single-word sample: ' + word + '/' + voice)
                sf.write(raw, audio, rate, subtype='FLOAT')
                note.write_text(json.dumps({'seed': seed, 'token_count': results[0].token_count}))
                mx.clear_cache()
            normalized, edits = normalize_clip(audio, rate)
            blob, stats = encode_clip(normalized, rate)
            checksum = hashlib.sha256(blob).hexdigest()
            filename = checksum[:24] + '.mp3'
            write_immutable(output / filename, blob)
            entry['samples'][voice] = {'path': '/static/' + PREFIX + '/' + filename,
                                       'sha256': checksum, 'bytes': len(blob), 'seed': seed,
                                       'synthesis_text': synthesis_text,
                                       **stats, **edits}
            print(json.dumps({'word': word, 'voice': voice, **stats}), flush=True)
        pilot['words'].append(entry)
        print(json.dumps({'completed_words': index, 'total': len(WORDS)}), flush=True)
    if file_hash(active_manifest) != before:
        raise RuntimeError('The active learning manifest changed during the pilot build')
    pilot['active_manifest_sha256'] = before
    (output / 'pilot.json').write_text(json.dumps(pilot, ensure_ascii=False, indent=2) + '\n')
    (output / 'index.html').write_text(render_preview(pilot))
    print(json.dumps({'pilot_words': len(WORDS), 'voices': len(VOICES), 'active_manifest_unchanged': True}))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--model-directory', required=True, type=Path)
    parser.add_argument('--raw-directory', required=True, type=Path)
    parser.add_argument('--output-root', type=Path, default=ROOT)
    args = parser.parse_args()
    build(args.model_directory, args.raw_directory, args.output_root)
