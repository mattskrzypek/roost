"""Exercise real installer plans, checkbox toggles and saved selection replay."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from platforms import detect, is_live_boot
from software import catalog


def run(*arguments: str) -> str:
    return subprocess.check_output(['bash', str(ROOT / 'install.sh'), *arguments], text=True)


def main() -> None:
    installed = '25 1 8:1 / / rw - ext4 /dev/vda1 rw'
    assert not is_live_boot(installed, 'root=/dev/vda1 ro')
    for mount in ('/run/archiso/bootmnt', '/run/live/medium', '/run/initramfs/live'):
        assert is_live_boot(f'26 25 11:0 / {mount} ro - iso9660 /dev/sr0 ro', '')
    for argument in ('boot=live', 'root=live:CDLABEL=Fedora', 'archisobasedir=arch'):
        assert is_live_boot(installed, argument)

    _, _, options = catalog(ROOT)
    default = run('--distro', 'cachyos', '--profile', 'pc', '--plan')
    assert 'steam' in default and 'AUR packages: none' in default and 'gimp' not in default
    for family, package, tool in (('arch', 'python', 'qt6-tools'),
                                  ('debian', 'python3', 'qdbus-qt6'),
                                  ('fedora', 'python3', 'qt6-qttools')):
        output = run('--distro', family, '--profile', 'pc', '--plan')
        native = set(next(line.removeprefix('Native packages: ') for line in output.splitlines()
                          if line.startswith('Native packages: ')).split(', '))
        assert {package, tool, 'kitty', 'fish'} <= native, output

    groups = sorted({option.category for option in options.values()} - {'core'})
    group = groups.index('desktop-extras') + 1
    with TemporaryDirectory(prefix='cachy-selection-') as temporary:
        selection = Path(temporary) / 'selected.txt'
        # A different distro can be previewed, but must be rejected before installation.
        distribution = detect(Path('/etc/os-release')).distribution
        other = 'fedora' if distribution == 'debian' else 'debian'
        checkboxes = subprocess.run(
            ['bash', str(ROOT / 'install.sh'), '--distro', other, '--profile', 'thinkpad',
             '--save-selection', str(selection)],
            input=f'{group}\n1\n\n\n', text=True, capture_output=True, check=False)
        assert '[ ]  1. alacritty' in checkboxes.stdout and '[x]  1. alacritty' in checkboxes.stdout
        assert 'alacritty' in selection.read_text().splitlines()
        assert checkboxes.returncode == 2 and f'Cannot install the {other} package plan' in checkboxes.stderr
        run('--distro', 'fedora', '--profile', 'pc', '--selection', str(selection), '--disable', 'alacritty', '--plan')
        output = run('--distro', 'debian', '--profile', 'pc', '--apps', 'none', '--enable',
                     'visual-studio-code-bin', '--enable', 'edgetx', '--plan')
        assert 'com.visualstudio.code' in output and 'AUR packages: none' in output and 'Manual setup: EdgeTX' in output
        output = run('--distro', 'cachyos', '--profile', 'pc', '--apps', 'none', '--enable',
                     'visual-studio-code-bin', '--plan')
        assert 'AUR packages: visual-studio-code-bin' in output


if __name__ == '__main__':
    main()
