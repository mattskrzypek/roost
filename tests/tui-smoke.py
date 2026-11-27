"""Drive the installer through a real PTY without changing the machine."""
import errno
import fcntl
import os
from pathlib import Path
import pty
import select
import struct
import subprocess
import sys
import termios
from tempfile import TemporaryDirectory
from time import monotonic

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from platforms import detect
from themes import THEMES


def check(theme_id: str) -> None:
    distribution = detect(Path('/etc/os-release')).distribution
    other = 'fedora' if distribution == 'debian' else 'debian'
    with TemporaryDirectory(prefix='pigeon-tui-') as temporary:
        selection = Path(temporary) / 'apps.txt'
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 20, 72, 0, 0))
        with subprocess.Popen(
            ['bash', str(ROOT / 'install.sh'), '--distro', other, '--save-selection', str(selection)],
            stdin=slave, stdout=slave, stderr=slave,
            env={**os.environ, 'TERM': 'xterm-256color'},
        ) as child:
            os.close(slave)
            output = bytearray()
            sent = False
            try:
                deadline = monotonic() + 14
                while monotonic() < deadline:
                    if select.select([master], [], [], 0.1)[0]:
                        try:
                            chunk = os.read(master, 16384)
                        except OSError as error:
                            if error.errno != errno.EIO:
                                raise
                            break
                        if not chunk:
                            break
                        output.extend(chunk)
                    if not sent and b'\x1b[?1049h' in output:
                        # Confirm distro, choose ThinkPad and the theme, toggle the first app in
                        # Appearance Extras, go back from review, then confirm it.
                        moves = b'j' * list(THEMES).index(theme_id)
                        os.write(master, b'\rj\r' + moves + b'\rj\r \rk\rj\r\r\r')
                        sent = True
                else:
                    raise AssertionError(output.decode(errors='replace'))
                assert child.wait(timeout=3) == 2, output.decode(errors='replace')
            finally:
                os.close(master)
                if child.poll() is None:
                    child.terminate()
        assert sent and b'\x1b[?1049l' in output
        assert f'Cannot install the {other} package plan'.encode() in output
        assert f'Theme: {THEMES[theme_id].name}'.encode() in output
        ids = selection.read_text().splitlines()
        assert 'awesome-terminal-fonts' in ids and 'steam' not in ids


if __name__ == '__main__':
    check('azorius')
    check('temur')
