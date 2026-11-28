"""Shared filesystem operations for reversible per-user configuration."""
import hashlib
import os
from pathlib import Path
import subprocess
from typing import TypedDict


class Entry(TypedDict):
    path: str
    existed: bool
    installed_sha256: str


def digest(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def target(home: Path, relative: str) -> Path:
    path = Path(relative)
    if path.is_absolute() or '..' in path.parts or not path.parts:
        raise ValueError(f'Unsafe relative path: {relative!r}')
    destination = home / path
    for item in (destination, *destination.parents):
        if item == home:
            break
        if item.is_symlink():
            raise ValueError(f'Symlink requires manual review: {item}')
    if destination.exists() and not destination.is_file():
        raise ValueError(f'Expected a regular file: {destination}')
    return destination


LEGACY_STATE = '.local/state/cachyosdotfiles'
# Files the profile installed before the repo was renamed from cachyosdotfiles. apply() backs them up and removes them.
LEGACY_FILES = ('.config/autostart/cachyosdotfiles-first-login.desktop', '.local/bin/cachyosdotfiles-first-login',
                '.config/cachyosdotfiles/panel.js', '.config/cachyosdotfiles/desktop-revision')


def migrate_state(home: Path) -> None:
    """Move state from the cachyosdotfiles name once, keeping every backup restorable under the new path."""
    old, new = home / LEGACY_STATE, home / '.local/state/pigeondotfiles'
    if old.is_symlink() or not old.is_dir():
        return
    if not new.exists():
        old.rename(new)
        return
    for item in old.iterdir():
        destination = new / item.name
        if item.name == 'backups' and destination.is_dir() and not item.is_symlink():
            for backup in item.iterdir():
                if not (destination / backup.name).exists():
                    backup.rename(destination / backup.name)
        elif not destination.exists():
            item.rename(destination)
    for leftover in (old / 'backups', old):
        try:
            leftover.rmdir()
        except OSError:
            pass


def run(arguments: list[str]) -> None:
    subprocess.run(arguments, check=True)


def write_key(home: Path, file: str, groups: tuple[str, ...], key: str, value: str) -> None:
    arguments = ['kwriteconfig6', '--file', str(target(home, '.config/' + file))]
    for group in groups:
        arguments.extend(['--group', group])
    run([*arguments, '--key', key, value])


def require_offline() -> None:
    result = subprocess.run(['pgrep', '-u', str(os.getuid()), '-x', 'plasmashell'], check=False, capture_output=True)
    if result.returncode == 0:
        raise RuntimeError('Log out of KDE, press Ctrl+Alt+F3, sign in, and run this command again. Plasma must be stopped.')
    if result.returncode != 1:
        raise RuntimeError(f'Cannot check Plasma session: pgrep exit={result.returncode}, stderr={result.stderr.decode()}')
