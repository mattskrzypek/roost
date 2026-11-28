"""Select an installed Linux family and resolve its package manager commands."""
from pathlib import Path
import os
import re
import shlex
import shutil
import subprocess
from typing import Literal, NamedTuple

from common import require_offline, run

Family = Literal['arch', 'debian', 'fedora']
FAMILIES: tuple[Family, ...] = ('arch', 'debian', 'fedora')
DISTRIBUTIONS: dict[str, Family] = {'arch': 'arch', 'cachyos': 'arch', 'debian': 'debian', 'fedora': 'fedora'}


class Host(NamedTuple):
    family: Family
    distribution: str
    version: str
    package_distribution: str


def detect(path: Path) -> Host:
    values: dict[str, str] = {}
    for line in path.read_text().splitlines():
        key, equal, value = line.partition('=')
        if equal and key in ('ID', 'VERSION_ID', 'ID_LIKE'):
            tokens = shlex.split(value)
            if key == 'ID_LIKE':
                values[key] = ' '.join(tokens)
            elif len(tokens) == 1:
                values[key] = tokens[0]
    distribution = values.get('ID', '')
    likes = values.get('ID_LIKE', '').split()
    package_distribution = distribution
    if distribution not in DISTRIBUTIONS:
        package_distribution = 'cachyos' if 'cachyos' in likes else next(
            (name for name in likes if name in DISTRIBUTIONS), '')
    if not package_distribution:
        raise ValueError(f'Unsupported distribution ID {distribution!r} with ID_LIKE {likes!r}. '
                         'Use a Debian, Fedora, Arch or CachyOS based system.')
    return Host(DISTRIBUTIONS[package_distribution], distribution, values.get('VERSION_ID', ''), package_distribution)


def version(executable: str) -> tuple[int, ...]:
    output = subprocess.check_output([executable, '--version'], text=True)
    value = re.search(r'\b(\d+)\.(\d+)(?:\.(\d+))?\b', output)
    if not value:
        raise ValueError(f'Could not parse {executable} version from {output!r}')
    return tuple(int(number) if number is not None else 0 for number in value.groups())


def is_live_boot(mountinfo: str, cmdline: str) -> bool:
    live_mounts = ('/run/archiso', '/run/live/medium', '/run/initramfs/live')
    mounts = [line.split()[4] for line in mountinfo.splitlines()]
    if any(mount == path or mount.startswith(path + '/') for mount in mounts for path in live_mounts):
        return True
    return any(argument == 'boot=live' or argument.startswith(('archisobasedir=', 'root=live:'))
               for argument in cmdline.split())


def validate_host(host: Host, selected: Family, offline: bool = True) -> tuple[int, ...]:
    """offline=False is for the GUI, which defers settings to the next login, before plasmashell starts."""
    if host.family != selected:
        raise ValueError(f'Selected {selected}, but the installed distribution is {host.distribution}.')
    if os.geteuid() == 0:
        raise PermissionError('Run as your normal user. The installer requests sudo for package and shell changes.')
    if os.uname().machine != 'x86_64':
        raise RuntimeError('The bundled Fresh and Starship releases require x86_64.')
    if is_live_boot(Path('/proc/self/mountinfo').read_text(), Path('/proc/cmdline').read_text()):
        raise RuntimeError('Boot the installed system before running the installer.')
    if host.distribution == 'debian' and host.version.isdecimal() and int(host.version) < 13:
        raise RuntimeError('This profile requires Debian 13 or later with Plasma 6.')
    if offline:
        require_offline()
    kwin = version('kwin_wayland')
    if kwin < (6, 3):
        raise RuntimeError('Install KDE Plasma 6.3 or later with KWin Wayland.')
    for variable, suffix in [('XDG_CONFIG_HOME', '.config'), ('XDG_DATA_HOME', '.local/share'),
                             ('XDG_STATE_HOME', '.local/state')]:
        if os.environ.get(variable) not in (None, '', str(Path.home() / suffix)):
            raise RuntimeError(f'This desktop profile expects the default {variable} location.')
    return kwin


def preview_fedora(packages: list[str]) -> None:
    installed_and_available = subprocess.check_output(
        ['dnf5', '-q', 'repoquery', '--queryformat', '%{name}\\n', *packages], text=True)
    missing = set(packages) - set(installed_and_available.splitlines())
    if missing:
        raise ValueError(f'Enabled Fedora repositories are missing: {", ".join(sorted(missing))}')
    print('DNF5 found every requested package. Review its transaction before confirming.', flush=True)


def install_native(family: Family, packages: list[str]) -> None:
    commands: dict[Family, list[str]] = {
        'arch': ['pacman', '-Syu', '--needed', '--'],
        'debian': ['apt-get', '--no-remove', 'install'],
        'fedora': ['dnf5', 'install'],
    }
    if family == 'debian':
        run(['sudo', 'apt-get', 'update'])
        run(['apt-get', '--simulate', *commands[family][1:], *packages])
    run(['sudo', *commands[family], *packages])


def qt_dbus() -> str:
    for path in (shutil.which('qdbus6'), shutil.which('qdbus-qt6'), '/usr/lib/qt6/bin/qdbus'):
        if path and os.access(path, os.X_OK):
            return path
    raise FileNotFoundError('Qt 6 D-Bus executable was not found after installing the platform tool package.')
