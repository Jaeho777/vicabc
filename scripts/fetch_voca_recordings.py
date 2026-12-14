"""Fetch only the reviewed, hash-pinned original files, never arbitrary URLs.

Offline build helper; not imported by the web application. Re-running it uses
verified cached originals and does not access the production database.
"""
import argparse
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import hashlib
import json
from pathlib import Path
import re
import time
from urllib.parse import urlsplit
from urllib.error import HTTPError
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
MAX_BYTES = 4_000_000
USER_AGENT = 'VICABC-audio-maintenance/1.0 (https://github.com/Jaeho777/vicabc)'


def validate_source(source, licenses):
    """Fail closed on a new license, unsafe path or unpinned original."""
    name = source['input_filename']
    if not name or Path(name).name != name or name in {'.', '..'} or '\\' in name:
        raise ValueError('Original filename must be a basename')
    for key, length in (('source_sha256', 64), ('source_sha1', 40)):
        if not re.fullmatch('[0-9a-f]{' + str(length) + '}', source.get(key, '')):
            raise ValueError('Missing original checksum')
    license_info = licenses.get(source.get('license'))
    if not license_info or license_info['url'] != source.get('license_url'):
        raise ValueError('Unapproved or mismatched recording license')
    if not source.get('creator') or not source.get('title') or not source.get('source_url', '').startswith('https://commons.wikimedia.org/wiki/File:'):
        raise ValueError('Recording attribution is required')
    if source.get('language') != 'en':
        raise ValueError('Only the selected English recordings are allowed')
    parsed = urlsplit(source['download_url'])
    if (parsed.scheme, parsed.netloc) != ('https', 'upload.wikimedia.org') or not parsed.path.startswith('/wikipedia/commons/') or parsed.query or parsed.fragment:
        raise ValueError('Only pinned Commons original URLs are allowed')


def original_matches(blob, source):
    return (len(blob) <= MAX_BYTES
            and hashlib.sha256(blob).hexdigest() == source['source_sha256']
            and hashlib.sha1(blob).hexdigest() == source['source_sha1'])


def retry_after_seconds(value):
    try:
        return max(1, int(value))
    except (TypeError, ValueError):
        try:
            return max(1, int((parsedate_to_datetime(value) - datetime.now(timezone.utc)).total_seconds()))
        except (TypeError, ValueError):
            return 60


def fetch_original(source, destination):
    target = destination / source['input_filename']
    if target.exists():
        if not original_matches(target.read_bytes(), source):
            raise ValueError('Existing original has an unexpected checksum')
        return
    for attempt in range(4):
        try:
            request = Request(source['download_url'], headers={'User-Agent': USER_AGENT})
            with urlopen(request, timeout=30) as response:
                if urlsplit(response.url).netloc != 'upload.wikimedia.org':
                    raise ValueError('Unexpected download redirect')
                blob = response.read(MAX_BYTES + 1)
            break
        except HTTPError as error:
            if attempt == 3 or error.code not in {429, 500, 502, 503, 504}:
                error.close()
                raise
            delay = retry_after_seconds(error.headers.get('Retry-After')) if error.code in {429, 503} else 2 ** attempt
            error.close()
            # Long provider-directed waits are split into short cancellable steps.
            while delay > 0:
                seconds = min(delay, 30)
                time.sleep(seconds)
                delay -= seconds
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    if not original_matches(blob, source):
        raise ValueError('Downloaded original differs from the pinned source')
    # Exclusive creation prevents silently replacing a concurrently written file.
    with target.open('xb') as output:
        output.write(blob)
    return True


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--destination', required=True, type=Path)
    args = parser.parse_args()
    sources = json.loads((ROOT / 'app/data/voca_recorded_sources.json').read_text())['words']
    licenses = json.loads((ROOT / 'app/data/voca_recording_licenses.json').read_text())
    for source in sources.values():
        validate_source(source, licenses)
    args.destination.mkdir(parents=True, exist_ok=True)
    for count, (word, source) in enumerate(sorted(sources.items()), 1):
        downloaded = fetch_original(source, args.destination)
        if downloaded:
            time.sleep(1)
        if count % 50 == 0:
            print(json.dumps({'verified_originals': count, 'total': len(sources)}), flush=True)
    print(json.dumps({'verified_originals': len(sources), 'database_access': False}))


if __name__ == '__main__':
    main()
