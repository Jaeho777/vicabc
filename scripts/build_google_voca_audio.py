"""Generate the approved 800-word Neural2 release offline from the website.

Default: no network, no credentials. --execute requires a separately reviewed
free allowance and an isolated Google project. No automatic retries. The three
approved MP3s are reused byte-for-byte. --activate is a separate offline step.
"""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
import fcntl
import hashlib
import io
import json
import os
from pathlib import Path
import subprocess
import threading
import unicodedata
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'audio/voca/google-neural2-v1'
ARCHIVE = 'app/data/archive/voca_audio_recorded_20261214.json'
SOURCE_HASH = 'e581302c054d31fa48933950f3f5f4a33c8e2a751d5af84a3fc5fc8e9bd401b8'
VOICE = 'en-US-Neural2-F'
CONFIG = {'audioEncoding': 'MP3', 'speakingRate': .94, 'pitch': 0, 'sampleRateHertz': 24000}
PREVIEW = 'audio/voca/google-neural2-preview-20261215-v1'
APPROVED = {
    'class': '5dc14eb946df95cab7c8bc51de0113c5fe541e8c3a0fa567c30c389165d9b179',
    'school': '29c9e5de2d3f7c02bd95fd1deda4dae4aa85ce12507321c5b4367029537fe7d4',
    'book': '8083cdb9883cc4debeeb20e76eefd44ae545f21fb2f598d543beba4607bbe2ce',
}
CHARACTER_LIMIT = 3874
RECOVERY_CHARACTER_LIMIT = 39
RECIPE = hashlib.sha256(json.dumps([VOICE, 'en-US', CONFIG], sort_keys=True).encode()).hexdigest()
DECODE_LOCK = threading.Lock()


def sha(blob):
    return hashlib.sha256(blob).hexdigest()


def source_manifest(root):
    archive = root / ARCHIVE
    path = archive if archive.is_file() else root / 'app/data/voca_audio.json'
    blob = path.read_bytes()
    if sha(blob) != SOURCE_HASH:
        raise ValueError('Unexpected source manifest; review the curriculum before generation')
    source = json.loads(blob)
    words = source['words']
    if len(words) != 800 or sum(map(len, words)) != 3889 or not set(APPROVED).issubset(words):
        raise ValueError('Expected the reviewed 800-word / 3,889-character inventory')
    for word in words:
        if not word or word != ' '.join(unicodedata.normalize('NFKC', word).strip().casefold().split()):
            raise ValueError('Input must be the normalized curriculum word')
    return source, blob


def plan(root=ROOT):
    source, _ = source_manifest(root)
    return {'words': len(source['words']), 'voice': VOICE, 'synthesis_rate': .94,
            'playback_rate': 1, 'reused_approved_words': list(APPROVED),
            'maximum_new_requests': len(source['words']) - len(APPROVED),
            'maximum_new_characters': CHARACTER_LIMIT, 'automatic_retries': 0}


def write_immutable(path, blob):
    if path.exists():
        if path.read_bytes() != blob:
            raise ValueError('Immutable file collision: ' + path.name)
        return
    with path.open('xb') as stream:
        stream.write(blob)


class Ledger:
    """Persist reservations before requests, including failed/uncertain requests."""
    def __init__(self, path, project, words):
        self.path, self.project = path, project
        self.words = set(words) - set(APPROVED)
        self.lock = threading.Lock()
        if path.is_symlink():
            raise ValueError('Ledger must not be a symlink')
        try:
            descriptor = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, 'w') as stream:
                json.dump({'project': project, 'recipe': RECIPE, 'requests': {}}, stream)

    def transact(self, callback):
        with self.lock, self.path.open('r+') as stream:
            fcntl.flock(stream, fcntl.LOCK_EX)
            state = json.load(stream)
            if state['project'] != self.project or state['recipe'] != RECIPE:
                raise ValueError('Ledger project/recipe mismatch')
            if not set(state['requests']).issubset(self.words):
                raise ValueError('Unexpected word in ledger')
            result = callback(state['requests'])
            stream.seek(0)
            json.dump(state, stream)
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())
            return result

    def claim(self, word):
        if word not in self.words:
            raise ValueError('Word is not in the approved new-request inventory')
        def change(requests):
            if word in requests:
                if requests[word]['state'] == 'recovery-authorized':
                    requests[word]['state'] = 'reserved'
                    return None
                if requests[word]['state'] != 'complete':
                    raise ValueError('Previous uncertain request; no automatic retry: ' + word)
                return requests[word]['record']
            if sum(map(len, requests)) + len(word) > CHARACTER_LIMIT:
                raise ValueError('Character ceiling exceeded')
            requests[word] = {'state': 'reserved', 'characters': len(word)}
            return None
        return self.transact(change)

    def authorize_interrupted_recovery(self, words):
        """Operator-only recovery, charged conservatively for both attempts."""
        words = set(words)
        if not words or not words.issubset(self.words):
            raise ValueError('Invalid interrupted recovery list')
        def change(requests):
            already = sum(len(w) * r.get('interrupted_attempts', 0) for w, r in requests.items())
            if already + sum(map(len, words)) > RECOVERY_CHARACTER_LIMIT:
                raise ValueError('Reviewed interruption allowance exceeded')
            for word in words:
                row = requests.get(word, {})
                if row.get('state') != 'reserved' or row.get('interrupted_attempts', 0) >= 3:
                    raise ValueError('Interrupted request exceeds the reviewed recovery count')
            for word in words:
                requests[word].update(state='recovery-authorized',
                                      interrupted_attempts=requests[word].get('interrupted_attempts', 0) + 1)
        self.transact(change)

    def accounting(self):
        def read(requests):
            return {'maximum_submitted_requests': sum(1 + r.get('interrupted_attempts', 0) for r in requests.values()),
                    'maximum_submitted_characters': sum(len(w) * (1 + r.get('interrupted_attempts', 0)) for w, r in requests.items()),
                    'reviewed_interrupted_requests': sum(r.get('interrupted_attempts', 0) for r in requests.values())}
        return self.transact(read)

    def complete(self, word, record):
        def change(requests):
            if requests[word]['state'] != 'reserved':
                raise ValueError('Request was not reserved')
            requests[word].update(state='complete', record=record)
        self.transact(change)


def synthesize(word, project, token):
    body = {'input': {'text': word}, 'voice': {'languageCode': 'en-US', 'name': VOICE},
            'audioConfig': CONFIG}
    request = urllib.request.Request('https://texttospeech.googleapis.com/v1/text:synthesize',
        data=json.dumps(body).encode(), headers={'Authorization': 'Bearer ' + token,
        'Content-Type': 'application/json', 'X-Goog-User-Project': project})
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read()).get('error', {})
            status = detail.get('status', '')
            reasons = ','.join(str(item.get('reason', '')) for item in detail.get('details', []))
            consumers = ','.join(str(item.get('metadata', {}).get('consumer', '')) for item in detail.get('details', []))
        except (ValueError, AttributeError):
            status, reasons, consumers = '', '', ''
        raise RuntimeError('TTS HTTP ' + str(error.code) + ' ' + str(status) + ' ' + reasons
                           + ' ' + consumers + '; no retry: ' + word) from None
    blob = base64.b64decode(result['audioContent'], validate=True)
    if not 512 <= len(blob) <= 256000:
        raise ValueError('Unexpected MP3 size: ' + word)
    return blob


def audio_stats(blob):
    """Decode every MP3, without trimming, normalizing, or changing phonemes."""
    import numpy as np
    import soundfile as sf
    # libsndfile's MPEG backend crashed in concurrent mpeg_init on macOS.
    # Serialize native decoding; network calls can remain bounded/concurrent.
    with DECODE_LOCK:
        audio, rate = sf.read(io.BytesIO(blob), dtype='float32')
    if audio.ndim != 1 or rate != 24000 or not np.isfinite(audio).all():
        raise ValueError('Invalid MP3 format/signal')
    duration = len(audio) / rate
    rms = float(np.sqrt(np.mean(audio ** 2)))
    if not .15 <= duration <= 5 or rms < .002:
        raise ValueError('Silent or invalid-duration MP3')
    return {'duration': round(duration, 4), 'rms': round(rms, 6),
            'peak': round(float(np.max(np.abs(audio))), 6), 'sample_rate': rate}


def render_catalog(manifest):
    rows = [{'word': word, 'path': '/' + 'static/' + record['path']}
            for word, record in manifest['words'].items()]
    encoded = json.dumps(rows, ensure_ascii=True).replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return (ROOT / 'scripts/templates/google_voca_catalog.html').read_text().replace('__RECORDINGS_JSON__', encoded)


def generate(root, project, token, ledger_path, sender=synthesize, inspect_audio=audio_stats,
             recover_interrupted=()):
    source, source_bytes = source_manifest(root)
    archive = root / ARCHIVE
    archive.parent.mkdir(parents=True, exist_ok=True)
    write_immutable(archive, source_bytes)
    active_bytes = (root / 'app/data/voca_audio.json').read_bytes()
    output = root / 'app/static' / PREFIX
    output.mkdir(parents=True, exist_ok=True)
    ledger = Ledger(ledger_path, project, source['words'])
    if recover_interrupted:
        ledger.authorize_interrupted_recovery(recover_interrupted)
    stop = threading.Event()

    def store(word, blob, reused=False):
        record = {'path': PREFIX + '/' + sha(blob)[:24] + '.mp3', 'sha256': sha(blob),
                  'bytes': len(blob), **inspect_audio(blob), 'input_text': word,
                  'reused_approved_sample': reused}
        write_immutable(root / 'app/static' / record['path'], blob)
        return record

    records = {}
    preview_root = root / 'app/static' / PREVIEW
    preview = json.loads((preview_root / 'preview.json').read_text())
    if preview['voice'] != VOICE:
        raise ValueError('Approved preview voice mismatch')
    for sample in preview['samples']:
        word = sample['word']
        if word not in APPROVED or Path(sample['file']).name != sample['file']:
            raise ValueError('Unexpected approved sample')
        blob = (preview_root / sample['file']).read_bytes()
        if sha(blob) != APPROVED[word]:
            raise ValueError('Approved sample changed')
        records[word] = store(word, blob, reused=True)
    if set(records) != set(APPROVED):
        raise ValueError('Missing approved samples')

    def work(word):
        if stop.is_set():
            raise RuntimeError('Stopped after another request failed')
        try:
            cached = ledger.claim(word)
            if cached:
                if Path(cached['path']).parent.as_posix() != PREFIX:
                    raise ValueError('Unexpected cached path')
                blob = (root / 'app/static' / cached['path']).read_bytes()
                if sha(blob) != cached['sha256']:
                    raise ValueError('Cached MP3 checksum mismatch')
                inspect_audio(blob)
                return word, cached
            blob = sender(word, project, token)
            record = store(word, blob)
            ledger.complete(word, record)
            return word, record
        except Exception:
            stop.set()
            raise

    pool = ThreadPoolExecutor(max_workers=4)
    try:
        futures = [pool.submit(work, word) for word in source['words'] if word not in APPROVED]
        for future in as_completed(futures):
            word, record = future.result()
            records[word] = record
            if len(records) % 50 == 0 or len(records) == 800:
                print(json.dumps({'completed_words': len(records), 'total': 800}), flush=True)
    finally:
        pool.shutdown(wait=True, cancel_futures=True)
    if set(records) != set(source['words']) or (root / 'app/data/voca_audio.json').read_bytes() != active_bytes:
        raise RuntimeError('Incomplete output or active manifest changed; no activation')
    manifest = {'version': 3, 'normalization': 'nfkc-casefold-whitespace-v1',
                'provider': 'google-cloud-text-to-speech', 'voice': VOICE, 'language_code': 'en-US',
                'audio_config': CONFIG, 'playback_rate': 1, 'recipe_sha256': RECIPE,
                'source_manifest_sha256': SOURCE_HASH, 'generated_at': datetime.now(timezone.utc).isoformat(),
                'generation': {**plan(root), **ledger.accounting()}, 'words': {w: records[w] for w in sorted(records)},
                'preview': records['hello']}
    (output / 'catalog.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    (output / 'index.html').write_text(render_catalog(manifest))
    return manifest


def activate(root=ROOT):
    source, _ = source_manifest(root)
    candidate = root / 'app/static' / PREFIX / 'catalog.json'
    manifest = json.loads(candidate.read_text())
    if (set(manifest['words']) != set(source['words']) or manifest['recipe_sha256'] != RECIPE
            or manifest['voice'] != VOICE or manifest['playback_rate'] != 1):
        raise ValueError('Candidate inventory/recipe mismatch')
    for word, record in manifest['words'].items():
        if Path(record['path']).parent.as_posix() != PREFIX or record['input_text'] != word:
            raise ValueError('Invalid candidate mapping')
        blob = (root / 'app/static' / record['path']).read_bytes()
        if sha(blob) != record['sha256'] or len(blob) != record['bytes']:
            raise ValueError('Candidate checksum mismatch')
        if word in APPROVED and sha(blob) != APPROVED[word]:
            raise ValueError('Approved sample changed')
        audio_stats(blob)
    active = root / 'app/data/voca_audio.json'
    if sha(active.read_bytes()) not in {SOURCE_HASH, sha(candidate.read_bytes())}:
        raise ValueError('Active manifest changed; refuse overwrite')
    temporary = active.with_suffix('.json.google-new')
    with temporary.open('xb') as stream:
        stream.write(candidate.read_bytes())
    temporary.replace(active)
    return {'activated_words': len(manifest['words']), 'manifest_sha256': sha(active.read_bytes())}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--execute', action='store_true')
    mode.add_argument('--activate', action='store_true')
    parser.add_argument('--project')
    parser.add_argument('--gcloud', type=Path)
    parser.add_argument('--private-ledger', type=Path)
    parser.add_argument('--recover-interrupted', nargs='+', default=[],
                        help='Operator-reviewed interrupted words only; both attempts count toward the cap')
    args = parser.parse_args(argv)
    if args.activate:
        print(json.dumps(activate()))
    elif args.execute:
        if not (args.project and args.gcloud and args.private_ledger):
            parser.error('Execution requires an explicitly reviewed project, gcloud and private-ledger')
        ledger = args.private_ledger.resolve()
        if ledger.is_relative_to(ROOT) or not ledger.parent.is_dir():
            parser.error('Keep the ledger in a private directory outside the repository')
        token = subprocess.run([str(args.gcloud), 'auth', 'print-access-token', '--quiet'],
                               capture_output=True, text=True, check=True).stdout.strip()
        if not token:
            raise RuntimeError('No OAuth token')
        result = generate(ROOT, args.project, token, ledger, recover_interrupted=args.recover_interrupted)
        print(json.dumps({'prepared_words': len(result['words']), 'active_manifest_changed': False}))
    else:
        print(json.dumps(plan(), ensure_ascii=False))


if __name__ == '__main__':
    main()
