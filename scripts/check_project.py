"""One macOS/Linux/WSL check command; does not connect to the live database."""
import argparse
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--node', default='node', help='Node 22 executable (default: node on PATH)')
    args = parser.parse_args()
    node = shutil.which(args.node)
    if not node:
        parser.error('Install Node.js 22 or pass --node /path/to/node. JavaScript checks are not skipped.')
    environment = {key: value for key, value in os.environ.items() if key not in {
        'DATABASE_URL', 'SQLALCHEMY_DATABASE_URI', 'VICABC_TEST_DATABASE_URI', 'SECRET_KEY',
    }}
    environment.update(VICABC_BOOTSTRAP_ON_START='0', PYTHONDONTWRITEBYTECODE='1')
    commands = [
        [sys.executable, '-m', 'pip', 'check'],
        [sys.executable, '-m', 'ruff', 'check', '.'],
        [sys.executable, '-B', '-m', 'unittest', 'discover', '-s', 'tests'],
        [node, '--test', *[str(path.relative_to(ROOT)) for path in sorted((ROOT / 'tests').glob('test_*.mjs'))]],
        [sys.executable, '-B', 'scripts/verify_media.py'],
    ]
    for command in commands:
        print('CHECK:', ' '.join(command), flush=True)
        subprocess.run(command, cwd=ROOT, env=environment, check=True)
    print('PASS: dependencies, static checks, Python, JavaScript and versioned media. No production DB used.')


if __name__ == '__main__':
    main()
