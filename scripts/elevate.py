"""Choose a graphical way to run one command as root: pkexec, else sudo with a graphical password prompt.

Standard library only. Debian ships pkexec as a separate package that KDE does not pull in, so a fresh
Debian Plasma install may only have sudo.
"""
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile

ASKPASS = Path(__file__).resolve().parent / 'askpass.py'


def stage_askpass(home: Path) -> Path:
    target = home / '.local/state/pigeondotfiles/askpass.py'
    target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=target.parent, delete=False) as handle:
        staged = Path(handle.name)
    try:
        shutil.copyfile(ASKPASS, staged)
        staged.chmod(0o700)
        staged.replace(target)
    finally:
        staged.unlink(missing_ok=True)
    return target


def root_command(arguments: list[str]) -> tuple[list[str], dict[str, str]]:
    if shutil.which('pkexec'):
        return ['pkexec', *arguments], dict(os.environ)
    if not shutil.which('sudo'):
        raise RuntimeError('Neither pkexec nor sudo is installed, so the installer cannot ask for administrator rights.')
    askpass = shutil.which('ksshaskpass')
    if askpass is None:
        askpass = str(stage_askpass(Path.home()))
    return ['sudo', '--askpass', '--', *arguments], {**os.environ, 'SUDO_ASKPASS': askpass}


def invoking_uid() -> int:
    """The desktop user who authorized this root process, from polkit or sudo, never from an argument."""
    for variable in ('PKEXEC_UID', 'SUDO_UID'):
        if variable in os.environ:
            return int(os.environ[variable])
    raise PermissionError('Run through pkexec or sudo from the graphical installer.')
