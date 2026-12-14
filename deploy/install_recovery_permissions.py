"""Add only the private drill paths to the existing MySQL AppArmor profile."""
import os
from pathlib import Path
import subprocess
import tempfile


def main():
    if os.geteuid() != 0:
        raise SystemExit('Run as root on the Linux recovery host.')
    profile = Path('/etc/apparmor.d/usr.sbin.mysqld')
    local = Path('/etc/apparmor.d/local/usr.sbin.mysqld')
    if not profile.exists():
        print('No packaged MySQL AppArmor profile; no profile was changed.')
        return
    if '<local/usr.sbin.mysqld>' not in profile.read_text():
        raise RuntimeError('Review this host profile manually; local include missing.')
    rules = Path(__file__).with_name('apparmor-mysql-recovery.rules').read_text()
    previous = local.read_text() if local.exists() else ''
    if rules.strip() in previous:
        print('Private restore rules already installed.')
        return
    if 'BEGIN VICABC PRIVATE RESTORE DRILL' in previous:
        raise RuntimeError('A different managed block exists; refusing to overwrite it.')
    os.umask(0o077)
    folder = Path(tempfile.mkdtemp(prefix='recovery-policy-', dir='/opt/vicabc-backups'))
    (folder / 'mysql-local.before').write_text(previous)
    try:
        local.write_text(previous.rstrip() + '\n\n' + rules)
        local.chmod(0o644)
        subprocess.run(['apparmor_parser', '-r', str(profile)], check=True)
    except BaseException:
        local.write_text(previous)
        local.chmod(0o644)
        subprocess.run(['apparmor_parser', '-r', str(profile)], check=False)
        raise
    print('Private MySQL drill paths permitted; production MySQL was not restarted.')


if __name__ == '__main__':
    main()
