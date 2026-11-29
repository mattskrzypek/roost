"""Apply reviewed per-user settings with a restorable snapshot."""
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from subprocess import CalledProcessError
from tempfile import NamedTemporaryFile, mkdtemp
from urllib.parse import quote
from typing import NamedTuple

from common import LEGACY_CONFIG_DIRS, LEGACY_FILES, STATE, Entry, digest, migrate_state, target, write_key
from restore import restore
from themes import DEFAULT_THEME, THEMED_FILES, THEMES, recolor
from software import string_list

ROOT = Path(__file__).resolve().parents[1]
SHORTCUTS = {
    'terminal': 'Meta+Return', 'launcher': 'Meta+Space', 'files': 'Meta+Shift+F',
    'browser': 'Meta+Shift+B\tMeta+Shift+Return', 'editor': 'Meta+Shift+N',
    'lock': 'Meta+Ctrl+L', 'monitor': 'Meta+Shift+M', 'theme': 'Meta+Ctrl+M',
    'passwords': 'Meta+Shift+/', 'screenshot': 'Print', 'shortcuts': 'Meta+Ctrl+K',
}


class Desktop(NamedTuple):
    distro: str
    kwin: tuple[int, ...]
    kitty: tuple[int, ...]
    qdbus: str


class Overlay(NamedTuple):
    pins: list[str]
    pc_only_prefixes: tuple[str, ...]
    pc_panel_widgets: tuple[str, ...]


def load_overlay(root: Path, home: Path) -> Overlay:
    path = root / 'private/overlay.json'
    if not path.is_file():
        return Overlay([], (), ())
    raw = json.loads(path.read_text())
    if not isinstance(raw, dict):
        raise ValueError('Expected an object in private/overlay.json')
    pins: list[str] = []
    entries = raw.get('optional_pins', [])
    if not isinstance(entries, list):
        raise ValueError('Expected optional_pins list in private/overlay.json')
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get('pin'), str):
            raise ValueError(f'Invalid optional pin entry: {entry!r}')
        commands = string_list(entry.get('commands', []))
        desktop_files = string_list(entry.get('desktop_files', []))
        if any(shutil.which(cmd) for cmd in commands) or any((home / rel).is_file() for rel in desktop_files):
            pins.append(entry['pin'])
    return Overlay(
        pins,
        tuple(string_list(raw.get('pc_only_prefixes', []))),
        tuple(string_list(raw.get('pc_panel_widgets', []))),
    )


def settings(apps: set[str], desktop: Desktop) -> list[tuple[str, tuple[str, ...], str, str]]:
    result: list[tuple[str, tuple[str, ...], str, str]] = [
        ('kdeglobals', ('General',), 'TerminalApplication', 'kitty'),
        ('kdeglobals', ('General',), 'TerminalService', 'kitty.desktop'),
        ('kdeglobals', ('KDE',), 'LookAndFeelPackage', 'org.kde.breezedark.desktop'),
        ('kdeglobals', ('KDE',), 'AnimationDurationFactor', '0.25'),
        ('kwinrc', ('Desktops',), 'Number', '4'),
        ('kwinrc', ('Desktops',), 'Rows', '1'),
        ('kwinrc', ('Plugins',), 'tileseditorEnabled', 'true'),
    ]
    if desktop.kwin >= (6, 8):
        result.append(('kwinrc', ('Plugins',), 'coop-quick-tile-gapsEnabled', 'true'))
    if 'brave-origin-bin' in apps:
        result.append(('kdeglobals', ('General',), 'BrowserApplication', 'brave-origin.desktop'))
    if 'com.brave.Browser' in apps:
        result.append(('kdeglobals', ('General',), 'BrowserApplication', 'com.brave.Browser.desktop'))
    for key, size in {'font': 9, 'menuFont': 10, 'fixed': 10, 'smallestReadableFont': 8,
                      'taskbarFont': 10, 'toolBarFont': 10}.items():
        family = 'JetBrainsMono Nerd Font Mono' if key == 'fixed' else 'JetBrainsMono Nerd Font'
        result.append(('kdeglobals', ('General',), key, f'{family},{size},-1,5,50,0,0,0,0,0'))
    for key, value in {'CommandAll1': 'Move', 'CommandAll3': 'Resize', 'CommandAllKey': 'Meta'}.items():
        result.append(('kwinrc', ('MouseBindings',), key, value))
    # In particular the ThinkPad keeps its own screen lock, idle and lid policies.
    shortcuts = {'Window Close': 'Alt+F4\tMeta+Q\tMeta+W', 'Window Fullscreen': 'Meta+F',
                 'Window to Next Screen': 'none', 'Window to Previous Screen': 'none',
                 'Overview': 'none', 'Switch to Next Desktop': 'Meta+Tab',
                 'Switch to Previous Desktop': 'Meta+Shift+Tab', 'Walk Through Windows': 'Alt+Tab',
                 'Walk Through Windows (Reverse)': 'Alt+Shift+Tab'}
    for direction in ('Left', 'Right', 'Up', 'Down'):
        edge = {'Up': 'Top', 'Down': 'Bottom'}.get(direction, direction)
        shortcuts[f'Window Quick Tile {edge}'] = f'Meta+Shift+{direction}'
        shortcuts[f'Switch Window {direction}'] = f'Meta+{direction}'
    for index in range(1, 11):
        shortcuts[f'Switch to Desktop {index}'] = f'Meta+{index % 10}'
        shortcuts[f'Window to Desktop {index}'] = f'Meta+Shift+{index % 10}'
    for key, value in shortcuts.items():
        result.append(('kglobalshortcutsrc', ('kwin',), key, f'{value},none,{key}'))
    for index in range(1, 11):
        result.append(('kglobalshortcutsrc', ('plasmashell',), f'activate task manager entry {index}',
                       'none,none,Task Manager'))
    for name, keys in SHORTCUTS.items():
        needed = {'browser': 'brave-origin-bin', 'passwords': 'bitwarden', 'screenshot': 'flameshot'}.get(name)
        equivalents = {'brave-origin-bin': 'com.brave.Browser', 'bitwarden': 'com.bitwarden.desktop'}
        if needed is None or needed in apps or equivalents.get(needed) in apps:
            result.append(('kglobalshortcutsrc', ('services', f'coop-{name}.desktop'), '_launch', keys))
    if 'flameshot' in apps:
        result.append(('kglobalshortcutsrc', ('services', 'org.kde.spectacle.desktop'), '_launch', 'none'))
    return result


def managed_block(previous: str, content: str) -> str:
    cleaned = re.sub(
        r'\n?# BEGIN (?:ROOST|PIGEONDOTFILES|CACHYOSDOTFILES)\n.*?\n# END (?:ROOST|PIGEONDOTFILES|CACHYOSDOTFILES)\n?',
        '', previous, flags=re.S,
    )
    prefix = '\n'.join(line for line in cleaned.splitlines() if line not in content.splitlines()).rstrip('\n')
    return (prefix + '\n\n' if prefix else '') + '# BEGIN ROOST\n' + content + '\n# END ROOST\n'


def replace(path: Path, data: bytes, mode: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as temporary:
        temp_path = Path(temporary.name)
        try:
            temporary.write(data)
            temporary.flush()
            os.chmod(temp_path, mode)
            os.replace(temp_path, path)
        finally:
            temp_path.unlink(missing_ok=True)


def prepare(home: Path, profile: str, apps: set[str], fresh: Path, desktop: Desktop, extras: dict[str, Path], theme_id: str) -> dict[str, tuple[bytes, int]]:
    files: dict[str, tuple[bytes, int]] = {}
    theme = THEMES[theme_id]
    overlay = load_overlay(ROOT, home)
    wallpaper_dir = f'.local/share/{theme_id}-pigeons/'
    scheme_path = f'.local/share/color-schemes/{theme.scheme}.colors'
    has_code = shutil.which('code') is not None
    pins = ['applications:systemsettings.desktop', 'preferred://filemanager']
    if 'brave-origin-bin' in apps:
        pins.append('applications:brave-origin.desktop')
    if 'com.brave.Browser' in apps:
        pins.append('applications:com.brave.Browser.desktop')
    pins.extend(overlay.pins)
    pins.append('applications:izzet-pigeons-workbench.desktop')
    extra_widgets = ''.join(f'if (desktopProfile) panel.addWidget("{widget}");\n' for widget in overlay.pc_panel_widgets)
    escaped_home = str(home).replace('\\', '\\\\').replace('"', '\\"').replace('$', '\\$').replace('`', '\\`')
    plugin_directory = '/usr/share/zsh/plugins/' if desktop.distro in ('arch', 'cachyos') else '/usr/share/'
    launcher_icon = 'org.cachyos.hello' if desktop.distro == 'cachyos' else 'start-here-kde'
    asset_roots = [ROOT / 'assets/home']
    if (ROOT / 'private/assets/home').is_dir():
        asset_roots.append(ROOT / 'private/assets/home')
    for assets in asset_roots:
        for source in sorted(assets.rglob('*')):
            if not source.is_file() or '__pycache__' in source.parts:
                continue
            relative = source.relative_to(assets).as_posix()
            if profile == 'thinkpad' and any(prefix in relative for prefix in overlay.pc_only_prefixes):
                continue
            if desktop.kwin < (6, 8) and 'coop-quick-tile-gaps/' in relative:
                continue
            if source.suffix == '.png':
                if relative.startswith('.local/share/izzet-pigeons/wallpaper') and theme_id != DEFAULT_THEME:
                    relative = wallpaper_dir + source.name
                    source = ROOT / 'assets/themes' / theme_id / source.name
                data = source.read_bytes()
            else:
                content = source.read_text().replace('@HOME@', escaped_home).replace('@URI_HOME@', quote(str(home), safe='/'))
                content = content.replace('@PROFILE@', profile).replace('@PINS@', ','.join(pins))
                content = content.replace('@EXTRA_PANEL_WIDGETS@', extra_widgets)
                content = content.replace('@QDBUS@', desktop.qdbus).replace('@LAUNCHER_ICON@', launcher_icon)
                content = content.replace('@WALLPAPER_DIR@', wallpaper_dir).replace('@COLOR_SCHEME@', theme.scheme)
                content = content.replace('@THEME_NAME@', theme.name)
                if relative in THEMED_FILES:
                    content = recolor(content, theme)
                    if source.name == 'IzzetPigeons.colors':
                        relative = scheme_path
                if source.name == 'zshrc':
                    content = content.replace('/usr/share/zsh/plugins/', plugin_directory)
                if source.name == 'izzet-pigeons.conf' and desktop.kitty < (0, 46):
                    content = '\n'.join(line for line in content.splitlines()
                                        if not line.startswith(('window_title_bar', 'window_drag_tolerance'))) + '\n'
                if source.name == 'coop-browser.desktop' and 'com.brave.Browser' in apps:
                    content = content.replace('Exec=brave-origin', 'Exec=flatpak run com.brave.Browser')
                if source.name == 'coop-passwords.desktop' and 'com.bitwarden.desktop' in apps:
                    content = content.replace('Exec=bitwarden', 'Exec=flatpak run com.bitwarden.desktop')
                if source.name == 'coop-editor.desktop' and not has_code:
                    content = content.replace('Exec=code', f'Exec=/usr/bin/kitty "{escaped_home}/.local/share/fresh-editor/fresh"')
                data = content.encode()
            executable = relative.startswith(('.local/bin/', '.local/share/kglobalaccel/', '.local/share/applications/'))
            files[relative] = (data, 0o755 if executable else 0o644)
    files['.local/share/fresh-editor/fresh'] = (fresh.read_bytes(), 0o755)
    files['.local/share/fresh-editor/install-receipt.toml'] = ((fresh.parent / 'install-receipt.toml').read_bytes(), 0o644)
    files['.local/share/fresh-editor/LICENSE'] = ((fresh.parent / 'LICENSE').read_bytes(), 0o644)
    for script_name in ('themes.py', 'theme_switch.py'):
        files[f'.local/share/roost/scripts/{script_name}'] = ((ROOT / 'scripts' / script_name).read_bytes(), 0o644)
    for themed_rel in sorted(THEMED_FILES):
        files[f'.local/share/roost/templates/{themed_rel}'] = ((ROOT / 'assets/home' / themed_rel).read_bytes(), 0o644)
    theme_state = json.dumps({
        'theme': theme_id,
        'profile': profile,
        'distro': desktop.distro,
        'kitty': list(desktop.kitty),
        'qdbus': desktop.qdbus,
    }, indent=2) + '\n'
    files['.config/roost/theme-state.json'] = (theme_state.encode(), 0o644)
    for relative, path in extras.items():
        executable = relative.startswith('.local/bin/') or bool(path.stat().st_mode & 0o111)
        files[relative] = (path.read_bytes(), 0o755 if executable else 0o644)
    revision = hashlib.sha256(files['.config/roost/panel.js'][0])
    for name in ('wallpaper.png', 'wallpaper-portrait.png'):
        revision.update(files[wallpaper_dir + name][0])
    revision.update(files[scheme_path][0])
    files['.config/roost/desktop-revision'] = ((revision.hexdigest() + '\n').encode(), 0o644)
    blocks = {
        '.config/fish/config.fish': 'source ~/.config/fish/izzet-pigeons.fish',
        '.config/kitty/kitty.conf': 'include ../coop-workstation/kitty.conf\ninclude izzet-pigeons.conf',
        '.zshrc': 'source "$HOME/.config/coop-workstation/zshrc"\nexport PATH="$HOME/.local/bin:$HOME/.local/share/fresh-editor:$PATH"'
                  '\neval "$(zoxide init zsh)"',
    }
    for relative, content in blocks.items():
        path = target(home, relative)
        original = path.read_text() if path.exists() else ''
        files[relative] = (managed_block(original, content).encode(), 0o644)
    return files


def apply(home: Path, profile: str, apps: set[str], fresh: Path, desktop: Desktop, extras: dict[str, Path], theme_id: str) -> Path:
    migrate_state(home)
    files = prepare(home, profile, apps, fresh, desktop, extras, theme_id)
    keys = settings(apps, desktop)
    paths = set(files) | {f'.config/{key[0]}' for key in keys}
    paths.update({'.config/plasma-org.kde.plasma.desktop-appletsrc', f'{STATE}/desktop-applied', *LEGACY_FILES})
    targets = {relative: target(home, relative) for relative in sorted(paths)}
    state = home / STATE / 'backups'
    if state.resolve() != state.absolute():
        raise ValueError(f'Backup directory must not contain symlinks: {state}')
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    backup = Path(mkdtemp(prefix='settings-', dir=state))
    entries: list[Entry] = []
    for relative, path in targets.items():
        if path.exists():
            saved = backup / 'files' / relative
            saved.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, saved)
        entries.append({'path': relative, 'existed': path.exists(), 'installed_sha256': ''})
    manifest = backup / 'manifest.json'
    manifest.write_text(json.dumps(entries, indent=2) + '\n')
    print(f'Settings backup: {backup}', flush=True)
    try:
        for relative, (data, mode) in files.items():
            path = targets[relative]
            if not path.exists() or path.read_bytes() != data:
                replace(path, data, mode)
        for file, groups, key, value in keys:
            write_key(home, file, groups, key, value)
        for relative in LEGACY_FILES:
            targets[relative].unlink(missing_ok=True)
        for old_dir in LEGACY_CONFIG_DIRS:
            try:
                (home / old_dir).rmdir()
            except OSError:
                pass
        (home / 'Projects').mkdir(exist_ok=True)
    except (OSError, ValueError, RuntimeError, CalledProcessError) as error:
        restore(home, backup)
        raise RuntimeError(f'Settings apply failed and was rolled back from {backup}') from error
    for entry in entries:
        path = targets[entry['path']]
        entry['installed_sha256'] = digest(path) if path.exists() else ''
    manifest.write_text(json.dumps(entries, indent=2) + '\n')
    return backup
