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
