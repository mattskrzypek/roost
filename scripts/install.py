"""Select a distro, device profile and applications before installing the shared desktop."""
import argparse
import curses
import os
from pathlib import Path
import pwd
import shutil
import sys
from tempfile import TemporaryDirectory

import tui
from common import run
from configure import Desktop, ROOT, apply
from plan import mapping, resolve, source
from platforms import DISTRIBUTIONS, Host, detect, install_native, preview_fedora, qt_dbus, validate_host, version
from software import catalog, checklist, expand, validate
from theme_switch import install_wallpapers
from themes import DEFAULT_THEME, THEMES
from upstream import download_extras, download_fresh


def choose_host(detected: Host, selected: str | None, interactive: bool) -> Host:
    if selected is None and interactive:
        selected = input(f'Distro (arch, cachyos, debian or fedora) [{detected.distribution}]: ').strip() or None
    if selected is None or selected == detected.distribution:
        return detected
    if selected not in DISTRIBUTIONS:
        raise ValueError(f'Choose a supported distro: {", ".join(DISTRIBUTIONS)}')
    return Host(DISTRIBUTIONS[selected], selected, '', selected)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--distro', choices=('arch', 'cachyos', 'debian', 'fedora'),
                        help='Choose a package backend. Defaults to the installed distro.')
    parser.add_argument('--profile', choices=('pc', 'thinkpad'))
    parser.add_argument('--theme', choices=THEMES, help='Choose a pigeon theme. Defaults to Izzet.')
    base_choices = parser.add_mutually_exclusive_group()
    base_choices.add_argument('--apps', help='Comma-separated default categories, or none')
    base_choices.add_argument('--selection', type=Path, help='Replay a file with one application ID per line')
    parser.add_argument('--enable', action='append', default=[], metavar='APP')
    parser.add_argument('--disable', action='append', default=[], metavar='APP')
    parser.add_argument('--save-selection', type=Path, help='Save app IDs to a new file for reuse')
    parser.add_argument('--plan', action='store_true', help='Print the plan without installing')
    parser.add_argument('--yes', action='store_true', help='Accept the profile preview without another prompt')
    parser.add_argument('--keep-login-shell', action='store_true')
    parser.add_argument('--plain', action='store_true', help='Use the line-based installer prompts')
    args = parser.parse_args()
    categories, defaults, options = catalog(ROOT)
    interactive = not args.plan and not args.yes
    detected = detect(Path('/etc/os-release'))
    full_screen = (interactive and not args.plain and sys.stdin.isatty() and sys.stdout.isatty()
                   and os.environ.get('TERM') not in (None, '', 'dumb'))
    host = choose_host(detected, args.distro, interactive and not full_screen)
    profile = args.profile
    theme_id = args.theme
    shell = 'leave current shell' if args.keep_login_shell else 'Fish'
    editable = args.apps is None and args.selection is None

    def initial(device: str) -> set[str]:
        if args.selection:
            selected = validate(options, set(args.selection.read_text().splitlines()))
        else:
            names = defaults[device] if args.apps is None else ([] if args.apps == 'none' else args.apps.split(','))
            selected = expand(categories, [name.strip() for name in names])
        return (selected | validate(options, set(args.enable))) - validate(options, set(args.disable))

    channels: dict[str, str] = {}
    if full_screen or (interactive and editable):
        packages = mapping(ROOT, host)
        channels = {key: source(host, packages, key, app)[0] for key, app in options.items()}

    if full_screen:
        try:
            profile, theme_id, selected = curses.wrapper(
                tui.configure, f'{host.distribution.title()}  /  {host.family}', profile,
                theme_id, options, channels, initial, editable,
                lambda selection: resolve(ROOT, host, options, selection), shell,
            )
        except KeyboardInterrupt:
            raise SystemExit('Cancelled before installation.') from None
    else:
        if profile is None:
            if not interactive:
                parser.error('--profile is required with --yes or --plan')
            profile = input('Device profile (pc or thinkpad): ').strip()
            if profile not in defaults:
                parser.error('choose pc or thinkpad')
        if theme_id is None and interactive and sys.stdin.isatty():
            print('Desktop themes: ' + ', '.join(THEMES))
            theme_id = input('Desktop theme [izzet]: ').strip().lower() or DEFAULT_THEME
            if theme_id not in THEMES:
                parser.error(f'choose one of {", ".join(THEMES)}')
        selected = initial(profile)
        if interactive and editable:
            selected = checklist(options, selected, channels)
    theme_id = theme_id or DEFAULT_THEME
    plan = resolve(ROOT, host, options, selected)
    print(f'Distro: {host.distribution} ({host.family})\nDevice: {profile}'
          f'\nTheme: {THEMES[theme_id].name}'
          f'\nSelected app IDs: {", ".join(sorted(selected)) or "core only"}'
          f'\nNative packages: {", ".join(plan.native)}'
          f'\nUser Flatpaks: {", ".join(plan.flatpaks) or "none"}'
          f'\nAUR packages: {", ".join(plan.aur) or "none"}'
          f'\nPinned downloads: {", ".join(plan.assets)}'
          f'\nLogin shell: {shell}', flush=True)
    for label, instructions in plan.manual:
        print(f'  Manual setup: {label}. {instructions}')
    if args.save_selection:
        with args.save_selection.open('x') as destination:
            for key in sorted(selected):
                print(key, file=destination)
    if args.plan:
        return
    if detected.distribution != host.distribution:
        parser.error(f'Cannot install the {host.distribution} package plan on {detected.distribution}.')
    kwin = validate_host(detected, host.family)
    if plan.aur and host.package_distribution == 'arch' and not shutil.which('yay'):
        raise RuntimeError('Selected AUR apps require an existing yay installation on this Arch-based distro.')
    if host.family == 'fedora':
        preview_fedora(plan.native)
    if not args.yes and input('Apply this plan? [y/N] ').strip().lower() != 'y':
        raise SystemExit('No changes made.')
    print('Preparing verified downloads…', flush=True)
    with TemporaryDirectory(prefix='roost-') as temp:
        directory = Path(temp)
        fresh = download_fresh(ROOT, directory)
        extras = download_extras(ROOT, directory, plan.assets)
        print('Installing native packages…', flush=True)
        install_native(host.family, plan.native)
        if plan.flatpaks:
            print('Installing Flatpaks…', flush=True)
            run(['flatpak', 'remote-add', '--user', '--if-not-exists', 'flathub',
                 'https://dl.flathub.org/repo/flathub.flatpakrepo'])
            run(['flatpak', 'install', '--user', 'flathub', *plan.flatpaks])
        if plan.aur:
            print('Installing AUR packages…', flush=True)
            run(['yay', '--aur', '-S', '--needed', '--diffmenu', '--', *plan.aur])
        print('Backing up settings and applying the desktop profile…', flush=True)
        desktop = Desktop(host.package_distribution, kwin, version('kitty'), qt_dbus())
        backup = apply(Path.home(), profile, set(plan.native) | set(plan.flatpaks) | set(plan.aur), fresh, desktop, extras, theme_id)
        install_wallpapers(Path.home(), ROOT)
    if not args.keep_login_shell:
        account = pwd.getpwuid(os.getuid())
        (backup / 'login-shell').write_text(account.pw_shell + '\n')
        if account.pw_shell != '/usr/bin/fish':
            if '/usr/bin/fish' not in Path('/etc/shells').read_text().splitlines():
                raise RuntimeError('Fish is not listed in /etc/shells. Verify the Fish package before changing the login shell.')
            run(['sudo', 'usermod', '--shell', '/usr/bin/fish', '--', account.pw_name])
    print(f'Sign into Plasma to finish setup. Restore settings with bash restore.sh {backup}')
    if plan.manual:
        print('Selected manual items still need their separate setup. See the plan above.')


if __name__ == '__main__':
    main()
