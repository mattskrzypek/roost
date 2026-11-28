"""Run the graphical installer's package and login shell changes through polkit or sudo."""
import argparse
import os
from pathlib import Path
import pwd
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from elevate import invoking_uid
from platforms import Family, detect

PACKAGE = re.compile(r'[a-zA-Z0-9][a-zA-Z0-9._+-]*')
FISH = '/usr/bin/fish'
PYSIDE: dict[Family, str] = {
    'arch': 'pyside6',
    'debian': 'python3-pyside6.qtwidgets',
    'fedora': 'python3-pyside6',
}


def install_command(family: Family, packages: list[str]) -> list[str]:
    """The GUI review page replaces the package manager's own confirmation prompt."""
    # APT reads a trailing + or - as an install/remove action, and DNF5 reads *.rpm as a local file.
    bad = [name for name in packages
           if not PACKAGE.fullmatch(name) or name.endswith(('+', '-')) or name.lower().endswith('.rpm')]
    if bad or not packages:
        raise ValueError(f'Invalid native package list: {bad or "empty"}')
    commands: dict[Family, list[str]] = {
        'arch': ['/usr/bin/pacman', '-Syu', '--needed', '--noconfirm', '--'],
        # PACKAGE rejects a leading dash, so names cannot be read as options.
        'debian': ['/usr/bin/apt-get', '--no-remove', '--yes', 'install'],
        'fedora': ['/usr/bin/dnf5', 'install', '--assumeyes'],
    }
    return [*commands[family], *packages]


def install_packages(family: Family, packages: list[str]) -> None:
    command = install_command(family, packages)
    environment = {**os.environ, 'DEBIAN_FRONTEND': 'noninteractive', 'LC_ALL': 'C.UTF-8'}
    if family == 'debian':
        print('::step Refreshing APT package metadata', flush=True)
        subprocess.run(['/usr/bin/apt-get', 'update'], check=True, env=environment, stdin=subprocess.DEVNULL)
    print('::step ' + ('Syncing and upgrading packages' if family == 'arch' else 'Installing native packages'),
          flush=True)
    subprocess.run(command, check=True, env=environment, stdin=subprocess.DEVNULL)


def shell_command(account: str, shells: str, shell: str) -> list[str] | None:
    if not Path(shell).is_absolute() or shell not in shells.splitlines():
        raise ValueError(f'Login shell {shell!r} must be an absolute path listed in /etc/shells.')
    if pwd.getpwnam(account).pw_shell == shell:
        return None
    return ['/usr/sbin/usermod', '--shell', shell, '--', account]


def set_shell(account: str, shell: str) -> None:
    command = shell_command(account, Path('/etc/shells').read_text(), shell)
    if command:
        print(f'::step Setting the login shell for {account} to {shell}', flush=True)
        subprocess.run(command, check=True, stdin=subprocess.DEVNULL)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--fish', action='store_true', help='Set Fish as the invoking user\'s login shell')
    mode.add_argument('--bootstrap-pyside', action='store_true', help='Install Qt for Python')
    mode.add_argument('--restore-shell', metavar='SHELL', help='Restore the invoking user\'s login shell')
    parser.add_argument('packages', nargs='*')
    args = parser.parse_args()
    if args.bootstrap_pyside or args.restore_shell is not None:
        if args.packages:
            parser.error('Package names are only accepted for native package installation.')
    elif not args.packages:
        parser.error('Provide native package names, --bootstrap-pyside or --restore-shell.')
    if os.geteuid() != 0:
        raise PermissionError('Run through pkexec or sudo from the graphical installer.')
    account = pwd.getpwuid(invoking_uid()).pw_name
    if args.restore_shell is not None:
        set_shell(account, args.restore_shell)
        return
    family = detect(Path('/etc/os-release')).family
    install_packages(family, [PYSIDE[family]] if args.bootstrap_pyside else args.packages)
    if args.fish:
        set_shell(account, FISH)


if __name__ == '__main__':
    main()
