"""Exercise real installer plans, checkbox toggles and saved selection replay."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest.mock import call, patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
from install import choose_host
from plan import mapping, resolve
from platforms import Host, detect, install_native, is_live_boot, validate_host
from software import catalog


def run(*arguments: str) -> str:
    return subprocess.check_output(['bash', str(ROOT / 'install.sh'), *arguments], text=True)


def check_platforms(path: Path) -> None:
    cases = (
        ('ID=endeavouros\nID_LIKE=arch\n', Host('arch', 'endeavouros', '', 'arch')),
        ('ID=nobara\nID_LIKE="fedora rhel"\n', Host('fedora', 'nobara', '', 'fedora')),
        ('ID=pika\nID_LIKE=debian\nVERSION_ID="4.0"\n', Host('debian', 'pika', '4.0', 'debian')),
        ('ID=debian\nVERSION_ID=""\n', Host('debian', 'debian', '', 'debian')),
        ('ID=cachyos\nID_LIKE=arch\n', Host('arch', 'cachyos', '', 'cachyos')),
        ('ID=custom\nID_LIKE="arch cachyos"\n', Host('arch', 'custom', '', 'cachyos')),
    )
    _, _, options = catalog(ROOT)
    for release, expected in cases:
        path.write_text(release)
        host = detect(path)
        assert host == expected, host
        assert choose_host(host, None, False) == host
        if host.family == 'debian':
            with patch('platforms.version', return_value=(6, 3, 0)):
                assert validate_host(host, host.family, offline=False) == (6, 3, 0)
        base = Host(host.family, host.package_distribution, '', host.package_distribution)
        assert mapping(ROOT, host) == mapping(ROOT, base)
        assert resolve(ROOT, host, options, set()) == resolve(ROOT, base, options, set())
    assert not mapping(ROOT, cases[4][1]).same
    assert 'kitty' in mapping(ROOT, cases[0][1]).same

    with patch('platforms.run') as command:
        install_native('debian', ['fish'])
        install_native('arch', ['fish'])
        assert command.call_args_list == [
            call(['sudo', 'apt-get', 'update']),
            call(['apt-get', '--simulate', '--no-remove', 'install', 'fish']),
            call(['sudo', 'apt-get', '--no-remove', 'install', 'fish']),
            call(['sudo', 'pacman', '-Syu', '--needed', '--', 'fish']),
        ]


def main() -> None:
    installed = '25 1 8:1 / / rw - ext4 /dev/vda1 rw'
    assert not is_live_boot(installed, 'root=/dev/vda1 ro')
    for mount in ('/run/archiso/bootmnt', '/run/live/medium', '/run/initramfs/live'):
        assert is_live_boot(f'26 25 11:0 / {mount} ro - iso9660 /dev/sr0 ro', '')
    for argument in ('boot=live', 'root=live:CDLABEL=Fedora', 'archisobasedir=arch'):
        assert is_live_boot(installed, argument)
    with TemporaryDirectory(prefix='pigeondotfiles-platform-') as room:
        check_platforms(Path(room) / 'os-release')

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
