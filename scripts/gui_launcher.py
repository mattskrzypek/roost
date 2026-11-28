"""Start the graphical installer, installing Qt for Python first through a polkit prompt if needed.

Standard library only: this runs on a freshly installed KDE desktop before anything else is installed.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys

HERE = Path(__file__).resolve().parent
LOG = Path.home() / '.local/state/pigeondotfiles/gui.log'


def has_pyside() -> bool:
    probe = [sys.executable, '-c', 'import PySide6.QtWidgets']
    return subprocess.run(probe, capture_output=True, check=False).returncode == 0


def tell(title: str, message: str) -> None:
    """Report a failure without Qt: kdialog, then notify-send, then open the log in the text editor."""
    LOG.parent.mkdir(parents=True, exist_ok=True)
    with LOG.open('a') as log:
        log.write(f'{title}: {message}\n')
    for command in (['kdialog', '--title', title, '--error', message], ['notify-send', '-u', 'critical', title, message],
                    ['xdg-open', str(LOG)]):
        if shutil.which(command[0]) and subprocess.run(command, check=False).returncode == 0:
            return


def main() -> None:
    sys.path.insert(0, str(HERE))
    from common import migrate_state
    from elevate import root_command
    from platforms import detect
    if os.geteuid() == 0:
        tell('Pigeon Installer', 'Start the installer as your normal user, not as root.')
        return
    migrate_state(Path.home())
    if not has_pyside():
        try:
            detect(Path('/etc/os-release'))
        except ValueError as error:
            tell('Pigeon Installer', str(error))
            return
        if (not shutil.which('pkexec') and shutil.which('sudo')
                and not any(shutil.which(helper) for helper in ('ksshaskpass', 'kdialog'))):
            tell('Pigeon Installer', 'To set up Qt for Python with sudo, install ksshaskpass or kdialog, '
                 'then reopen Pigeon Installer.')
            return
        try:
            command, environment = root_command(['/usr/bin/python3', '-B', str(HERE / 'privileged.py'),
                                                 '--bootstrap-pyside'])
        except OSError as error:
            tell('Pigeon Installer', f'Cannot prepare the password prompt: {error}')
            return
        except RuntimeError as error:
            tell('Pigeon Installer', str(error))
            return
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with LOG.open('a') as log:
            log.write('Installing Qt for Python: ' + ' '.join(command) + '\n')
            log.flush()
            result = subprocess.run(command, stdout=log, stderr=subprocess.STDOUT, env=environment,
                                    stdin=subprocess.DEVNULL, check=False)
        if result.returncode != 0 or not has_pyside():
            tell('Pigeon Installer',
                 f'Could not set up Qt for Python (exit {result.returncode}). Details: {LOG}')
            return
    os.execv(sys.executable, [sys.executable, '-B', str(HERE / 'gui.py')])


if __name__ == '__main__':
    main()
