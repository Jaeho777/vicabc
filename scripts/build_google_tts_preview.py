"""Build THREE review-only Google Neural2 MP3s; default is an offline dry run.

This is not a billing-limit service. Review the billing account's monthly usage
first. API/billing setup and shutdown are separate operator steps. Credentials
stay local; neither the website nor this preview makes runtime TTS requests.
"""
import argparse
import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import subprocess
import urllib.error
import urllib.request

ROOT = Path(__file__).resolve().parents[1]
WORDS = ('class', 'school', 'book')
VOICE = 'en-US-Neural2-F'
PREFIX = 'audio/voca/google-neural2-preview-20261215-v1'
CHARACTER_LIMIT = 15
ENDPOINT = 'https://texttospeech.googleapis.com/v1/text:synthesize'


def request_body(word):
    if word not in WORDS:
        raise ValueError('This preview only permits class, school and book')
    return {'input': {'text': word},
            'voice': {'languageCode': 'en-US', 'name': VOICE},
            'audioConfig': {'audioEncoding': 'MP3', 'speakingRate': .94,
                            'pitch': 0, 'sampleRateHertz': 24000}}


def plan():
    return {'mode': 'offline-plan', 'voice': VOICE, 'words': list(WORDS),
            'total_input_characters': sum(len(w) for w in WORDS),
            'maximum_requests': len(WORDS), 'automatic_retries': 0,
            'active_learning_audio_changed': False}


def reserve(ledger_path, project, word):
    """Reserve BEFORE sending; a timeout remains consumed, never auto-retried."""
    request_body(word)
    if ledger_path.is_symlink():
        raise ValueError('Ledger must not be a symlink')
    try:
        descriptor = os.open(ledger_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        pass
    else:
        with os.fdopen(descriptor, 'w') as stream:
            json.dump({'project': project, 'voice': VOICE, 'reserved': []}, stream)
    # The directory is private and the CLI is a single operator process. Lock
    # the file so two invocations cannot reserve the same word concurrently.
    import fcntl
    with ledger_path.open('r+') as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        state = json.load(stream)
        if state['project'] != project or state['voice'] != VOICE:
            raise ValueError('Ledger belongs to a different project or voice')
        if word in state['reserved']:
            raise ValueError('Already reserved; automatic retries are prohibited: ' + word)
        if any(w not in WORDS for w in state['reserved']):
            raise ValueError('Unexpected ledger content')
        if sum(len(w) for w in state['reserved']) + len(word) > CHARACTER_LIMIT:
            raise ValueError('15-character preview limit exceeded')
        state['reserved'].append(word)
        stream.seek(0)
        json.dump(state, stream)
        stream.truncate()
        stream.flush()
        os.fsync(stream.fileno())


def synthesize(word, project, token):
    request = urllib.request.Request(
        ENDPOINT, data=json.dumps(request_body(word)).encode(),
        headers={'Authorization': 'Bearer ' + token, 'Content-Type': 'application/json',
                 'X-Goog-User-Project': project})
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            result = json.load(response)
    except urllib.error.HTTPError as error:
        # Do not log headers, credentials, or the entire API response.
        raise RuntimeError('TTS HTTP ' + str(error.code) + '; no retry performed') from None
    blob = base64.b64decode(result['audioContent'], validate=True)
    if not 512 <= len(blob) <= 256000:
        raise ValueError('Unexpected MP3 size')
    if not (blob.startswith(b'ID3') or blob[0] == 255 and blob[1] & 224 == 224):
        raise ValueError('Response is not an MP3')
    return blob


def render_preview(preview):
    encoded = json.dumps(preview, ensure_ascii=True)
    encoded = encoded.replace('<', '\\u003c').replace('>', '\\u003e').replace('&', '\\u0026')
    return (ROOT / 'scripts/templates/google_tts_preview.html').read_text().replace('__PREVIEW_JSON__', encoded)


def build(project, token, ledger_path, root=ROOT, sender=synthesize):
    active_path = root / 'app/data/voca_audio.json'
    active_bytes = active_path.read_bytes()
    active = json.loads(active_bytes)
    if not set(WORDS).issubset(active['words']):
        raise ValueError('Preview words must be in the active curriculum')
    output = root / 'app/static' / PREFIX
    output.mkdir(parents=True, exist_ok=True)
    if any(output.iterdir()):
        raise ValueError('Preview output already exists; inspect it instead of regenerating')
    preview = {**plan(), 'mode': 'listening-review-only', 'provider': 'Google Cloud Text-to-Speech',
               'generated_at': datetime.now(timezone.utc).isoformat(), 'playback_rate': 1,
               'active_manifest_sha256': hashlib.sha256(active_bytes).hexdigest(), 'samples': []}
    for word in WORDS:
        reserve(ledger_path, project, word)
        blob = sender(word, project, token)
        digest = hashlib.sha256(blob).hexdigest()
        filename = word + '-' + digest[:12] + '.mp3'
        with (output / filename).open('xb') as stream:
            stream.write(blob)
        preview['samples'].append({'word': word, 'file': filename, 'sha256': digest,
                                   'bytes': len(blob), 'input_characters': len(word)})
    if active_path.read_bytes() != active_bytes:
        raise RuntimeError('Active learning manifest changed during preview generation')
    (output / 'preview.json').write_text(json.dumps(preview, ensure_ascii=False, indent=2) + '\n')
    (output / 'index.html').write_text(render_preview(preview))
    return preview


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true', help='Requires a separately reviewed free allowance')
    parser.add_argument('--project')
    parser.add_argument('--gcloud', type=Path)
    parser.add_argument('--private-ledger', type=Path)
    args = parser.parse_args(argv)
    if not args.execute:
        print(json.dumps(plan(), ensure_ascii=False))
        return 0
    if not (args.project and args.gcloud and args.private_ledger):
        parser.error('Execution requires project, gcloud and private-ledger')
    ledger = args.private_ledger.resolve()
    if ledger.is_relative_to(ROOT) or not ledger.parent.is_dir():
        parser.error('Ledger must be in an existing private directory outside the repository')
    result = subprocess.run([str(args.gcloud), 'auth', 'print-access-token', '--quiet'],
                            capture_output=True, text=True, check=True)
    token = result.stdout.strip()
    if not token:
        raise RuntimeError('No OAuth access token')
    preview = build(args.project, token, ledger)
    print(json.dumps({'generated': len(preview['samples']),
                      'input_characters': preview['total_input_characters'],
                      'active_learning_audio_changed': False}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
