"""Non-interactive install pipeline that the GUI runs after its review page.

Reads one JSON request, prints `::step <label>` lines for progress, asks for root once through pkexec,
and stages the desktop settings for the next login.
"""
import json
import os
from pathlib import Path
import pwd
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import STATE, migrate_state
from configure import ROOT
from elevate import root_command
from pending import Request, stage
from plan import Plan, resolve
from platforms import Host, detect, qt_dbus, validate_host, version
from software import App, catalog, validate
from theme_switch import install_wallpapers
from themes import THEMES
from upstream import download_extras, download_fresh


def load(raw: object, options: dict[str, App], detected: Host) -> tuple[str, str, set[str], bool]:
    if not isinstance(raw, dict) or set(raw) != {'profile', 'theme', 'apps', 'fish'}:
        raise ValueError('Request needs exactly profile, theme, apps and fish')
    profile, theme, apps, fish = raw['profile'], raw['theme'], raw['apps'], raw['fish']
    if profile not in ('pc', 'thinkpad') or theme not in THEMES or not isinstance(fish, bool):
        raise ValueError(f'Invalid profile, theme or shell choice: {profile!r}, {theme!r}, {fish!r}')
    if not isinstance(apps, list) or not all(isinstance(item, str) for item in apps):
        raise ValueError('apps must be a list of application IDs')
    selected = validate(options, set(apps))
    if resolve(ROOT, detected, options, selected).aur:
        raise ValueError('AUR builds need PKGBUILD review in a terminal and are not installed by the GUI.')
    return profile, theme, selected, fish


def original_shell(home: Path, current: str) -> str:
    """Record the shell before the first change. Fish is set before settings are staged, so a failed run
    followed by a retry would otherwise record Fish as the original."""
    record = home / STATE / 'original-login-shell'
    if not record.is_file():
        record.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        record.write_text(current + '\n')
    return record.read_text().strip()


def step(label: str) -> None:
    print(f'::step {label}', flush=True)


def run(arguments: list[str], environment: dict[str, str] | None = None) -> None:
    print('$ ' + ' '.join(arguments), flush=True)
    subprocess.run(arguments, check=True, stdin=subprocess.DEVNULL, env=environment)


def install(plan: Plan, fish: bool) -> None:
    privileged = [*(['--fish'] if fish else []), *plan.native]
    step('Waiting for your password')
    run(*root_command(['/usr/bin/python3', '-B', str(ROOT / 'scripts/privileged.py'), *privileged]))
    if plan.flatpaks:
        step('Installing Flatpaks')
        run(['flatpak', 'remote-add', '--user', '--if-not-exists', 'flathub',
             'https://dl.flathub.org/repo/flathub.flatpakrepo'])
        remotes = subprocess.check_output(['flatpak', 'remotes', '--user', '--columns=name,url'], text=True)
        urls = [line.split()[1] for line in remotes.splitlines() if line.split()[:1] == ['flathub'] and len(line.split()) > 1]
        if urls != ['https://dl.flathub.org/repo/']:
            raise RuntimeError(f'Your user remote named flathub points at {urls or "nothing"}, not Flathub. '
                               'Fix or remove it with Discover, then try again.')
        run(['flatpak', 'install', '--user', '--noninteractive', '--assumeyes', 'flathub', *plan.flatpaks])


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit('Usage: gui_install.py REQUEST.json')
    migrate_state(Path.home())
    _, _, options = catalog(ROOT)
    detected = detect(Path('/etc/os-release'))
    profile, theme, selected, fish = load(json.loads(Path(sys.argv[1]).read_text()), options, detected)
    step('Checking this computer')
    kwin = validate_host(detected, detected.family, offline=False)
    plan = resolve(ROOT, detected, options, selected)
    previous_shell = original_shell(Path.home(), pwd.getpwuid(os.getuid()).pw_shell)
    with TemporaryDirectory(prefix='roost-') as temp:
        directory = Path(temp)
        step('Downloading and verifying pinned releases')
        download_fresh(ROOT, directory)
        extras = download_extras(ROOT, directory, plan.assets)
        install(plan, fish)
        step('Staging desktop settings for your next login')
        # Probe versions now: running kwin_wayland --version from the early login hook started a desktop portal
        # with no display, and that stuck job later blocked Plasma's logout (seen on Debian 13 Plasma 6.3).
        desktop = {'kwin': list(kwin), 'kitty': list(version('kitty')), 'qdbus': qt_dbus()}
        request: Request = {
            'distro': detected.package_distribution, 'profile': profile, 'theme': theme,
            'apps': sorted(plan.native + plan.flatpaks),
            'login_shell': previous_shell if fish else None, 'desktop': desktop,
            'extras': {relative: path.relative_to(directory).as_posix() for relative, path in extras.items()},
        }
        stage(Path.home(), request, directory, ROOT)
        install_wallpapers(Path.home(), ROOT)
    step('Done')


if __name__ == '__main__':
    main()
