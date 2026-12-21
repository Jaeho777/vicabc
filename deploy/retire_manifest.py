"""Print exact Git deletions and old hashes; never inspect/delete live files.

Usage: python deploy/retire_manifest.py DEPLOYED_COMMIT [CANDIDATE_COMMIT]
Review output and save as retire-manifest.json in the private server staging tree.
Renames are old-file retirement plus a new file, not inferred directory cleanup.
"""

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from deploy.release_guard import safe_path


def revision(value):
    return subprocess.check_output(
        ['git', 'rev-parse', '--verify', value + '^{commit}'], cwd=ROOT, text=True,
    ).strip()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('deployed_commit')
    parser.add_argument('candidate_commit', nargs='?', default='HEAD')
    args = parser.parse_args()
    previous, candidate = revision(args.deployed_commit), revision(args.candidate_commit)
    removed = subprocess.check_output([
        'git', 'diff', '--no-renames', '--diff-filter=D', '--name-only', '-z', previous, candidate,
    ], cwd=ROOT).decode().split('\0')
    result = {}
    for name in filter(None, removed):
        safe_path(ROOT, name)
        original = subprocess.check_output(['git', 'show', previous + ':' + name], cwd=ROOT)
        result[name] = hashlib.sha256(original).hexdigest()
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == '__main__':
    main()
