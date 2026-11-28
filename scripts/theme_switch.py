"""Switch the active Roost wallpaper and matching application palettes live without logging out."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
from tempfile import NamedTemporaryFile
from urllib.parse import quote

sys.path.insert(0, str(Path(__file__).resolve().parent))
from themes import DEFAULT_THEME, THEMED_FILES, THEMES, recolor

ROOST_SHARE = '.local/share/roost'
THEME_STATE = '.config/roost/theme-state.json'


def atomic_write(path: Path, data: bytes, mode: int = 0o644) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        staged = Path(handle.name)
    try:
        staged.write_bytes(data)
        staged.chmod(mode)
        staged.replace(path)
    finally:
        staged.unlink(missing_ok=True)


def install_wallpapers(home: Path, root: Path) -> Path:
    """Copy all 20 landscape and portrait wallpapers into ~/.local/share/roost/wallpapers for offline switching."""
    destination = home / ROOST_SHARE / 'wallpapers'
    for theme_id in THEMES:
        source_dir = (
            root / 'assets/home/.local/share/izzet-pigeons'
            if theme_id == DEFAULT_THEME
            else root / 'assets/themes' / theme_id
        )
        target_dir = destination / theme_id
        target_dir.mkdir(parents=True, exist_ok=True)
        for name in ('wallpaper.png', 'wallpaper-portrait.png'):
            atomic_write(target_dir / name, (source_dir / name).read_bytes(), 0o644)
    return destination


def resolve_wallpaper_source(home: Path, theme_id: str, name: str, assets_root: Path | None) -> Path:
    candidates: list[Path] = []
    if assets_root is not None:
        candidates.append(
            assets_root / 'home/.local/share/izzet-pigeons' / name
            if theme_id == DEFAULT_THEME
            else assets_root / 'themes' / theme_id / name
        )
    candidates.append(home / ROOST_SHARE / 'wallpapers' / theme_id / name)
    repo_assets = Path(__file__).resolve().parents[1] / 'assets'
    candidates.append(
        repo_assets / 'home/.local/share/izzet-pigeons' / name
        if theme_id == DEFAULT_THEME
        else repo_assets / 'themes' / theme_id / name
    )
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f'Wallpaper {name} for theme {theme_id!r} not found. Run Roost Installer once to install the theme gallery.'
    )


def resolve_template(home: Path, relative: str, assets_root: Path | None) -> str:
    candidates: list[Path] = []
    if assets_root is not None:
        candidates.append(assets_root / 'home' / relative)
    candidates.append(home / ROOST_SHARE / 'templates' / relative)
    candidates.append(Path(__file__).resolve().parents[1] / 'assets/home' / relative)
    for candidate in candidates:
        if candidate.is_file():
            return candidate.read_text()
    raise FileNotFoundError(f'Missing Roost theme template: {relative}')


def find_qdbus(recorded: str | None = None) -> str | None:
    for path in (recorded, shutil.which('qdbus6'), shutil.which('qdbus-qt6'), '/usr/lib/qt6/bin/qdbus'):
        if path and os.access(path, os.X_OK):
            return path
    return None


def read_state(home: Path) -> dict[str, object]:
    path = home / THEME_STATE
    if path.is_file():
        raw = json.loads(path.read_text())
        if isinstance(raw, dict):
            return raw
    return {}


def current_theme(home: Path) -> str:
    state = read_state(home)
    theme_id = state.get('theme')
    if isinstance(theme_id, str) and theme_id in THEMES:
        return theme_id
    panel = home / '.config/roost/panel.js'
    if panel.is_file():
        match = re.search(r'/\.local/share/([a-z]+)-pigeons/', panel.read_text())
        if match and match.group(1) in THEMES:
            return match.group(1)
    return DEFAULT_THEME


def update_persisted_login_files(
    home: Path, theme_id: str, wallpaper_bytes: dict[str, bytes], scheme_bytes: bytes, applied_live: bool,
) -> None:
    theme = THEMES[theme_id]
    wallpaper_dir = f'.local/share/{theme_id}-pigeons/'
    panel_path = home / '.config/roost/panel.js'
    if panel_path.is_file():
        panel = panel_path.read_text()
        panel = re.sub(r'\.local/share/[a-z]+-pigeons/', wallpaper_dir, panel)
        panel = re.sub(r'print\(".* desktop ready\."\);', f'print("{theme.name} desktop ready.");', panel)
        atomic_write(panel_path, panel.encode(), 0o644)

    login_script = home / '.local/bin/roost-first-login'
    if login_script.is_file():
        script = login_script.read_text()
        script = re.sub(r"!= '[A-Za-z]+Pigeons'", f"!= '{theme.scheme}'", script)
        script = re.sub(r"plasma-apply-colorscheme '[A-Za-z]+Pigeons'", f"plasma-apply-colorscheme '{theme.scheme}'", script)
        script = re.sub(r"\*'.* desktop ready\.'\*", f"*'{theme.name} desktop ready.'*", script)
        atomic_write(login_script, script.encode(), 0o755)

    autostart = home / '.config/autostart/roost-first-login.desktop'
    if autostart.is_file():
        entry = re.sub(r'^Name=.* desktop setup$', f'Name={theme.name} desktop setup', autostart.read_text(), flags=re.M)
        atomic_write(autostart, entry.encode(), 0o644)

    if panel_path.is_file():
        revision = hashlib.sha256(panel_path.read_bytes())
        for name in ('wallpaper.png', 'wallpaper-portrait.png'):
            revision.update(wallpaper_bytes[name])
        revision.update(scheme_bytes)
        rev_bytes = (revision.hexdigest() + '\n').encode()
        atomic_write(home / '.config/roost/desktop-revision', rev_bytes, 0o644)
        applied = home / '.local/state/roost/desktop-applied'
        if applied_live:
            if applied.is_file():
                atomic_write(applied, rev_bytes, 0o644)
        else:
            applied.unlink(missing_ok=True)


def reload_kitty(home: Path) -> None:
    uid = os.getuid()
    target_env = b'HOME=' + os.fsencode(str(home))
    proc = Path('/proc')
    if not proc.is_dir():
        return
    for entry in proc.iterdir():
        if not entry.name.isdigit():
            continue
        try:
            if entry.stat().st_uid != uid or (entry / 'comm').read_text().strip() != 'kitty':
                continue
            if target_env in (entry / 'environ').read_bytes().split(b'\0'):
                os.kill(int(entry.name), signal.SIGUSR1)
        except (OSError, PermissionError, ValueError):
            continue


def apply_live_session(home: Path, theme_id: str, qdbus: str | None) -> bool:
    env_home = os.environ.get('HOME')
    if not env_home or Path(env_home).resolve() != home.resolve():
        return False
    reload_kitty(home)
    dbus = find_qdbus(qdbus)
    if not dbus or not os.environ.get('DBUS_SESSION_BUS_ADDRESS'):
        return False
    if subprocess.run([dbus, 'org.kde.plasmashell', '/PlasmaShell'], check=False, capture_output=True).returncode != 0:
        return False
    theme = THEMES[theme_id]
    if shutil.which('plasma-apply-colorscheme'):
        subprocess.run(['plasma-apply-colorscheme', theme.scheme], check=False, capture_output=True)
    if shutil.which('kwriteconfig6'):
        subprocess.run(
            ['kwriteconfig6', '--file', str(home / '.config/kdeglobals'), '--group', 'General', '--key', 'ColorScheme', theme.scheme],
            check=False,
        )
    uri_home = quote(str(home), safe='/')
    js = (
        'const desktops = desktopsForActivity(currentActivity());\n'
        f'const wallpaper = "file://{uri_home}/.local/share/{theme_id}-pigeons/";\n'
        'for (const desktop of desktops) {\n'
        '    if (desktop.screen < 0) continue;\n'
        '    const geometry = screenGeometry(desktop.screen);\n'
        '    const portrait = geometry.height > geometry.width;\n'
        '    desktop.wallpaperPlugin = "org.kde.image";\n'
        '    desktop.currentConfigGroup = ["Wallpaper", "org.kde.image", "General"];\n'
        '    desktop.writeConfig("Image", wallpaper + (portrait ? "wallpaper-portrait.png" : "wallpaper.png"));\n'
        '    desktop.reloadConfig();\n'
        '}\n'
    )
    subprocess.run([dbus, 'org.kde.plasmashell', '/PlasmaShell', 'org.kde.PlasmaShell.evaluateScript', js],
                   check=False, capture_output=True)
    return True


def switch_theme(home: Path, theme_id: str, assets_root: Path | None = None) -> None:
    if theme_id not in THEMES:
        raise ValueError(f'Unknown theme {theme_id!r}. Choose one of: {", ".join(THEMES)}')
    theme = THEMES[theme_id]
    state = read_state(home)
    previous = current_theme(home)
    kitty_ver = state.get('kitty')
    old_kitty = (
        isinstance(kitty_ver, list)
        and len(kitty_ver) >= 2
        and isinstance(kitty_ver[0], int)
        and isinstance(kitty_ver[1], int)
        and (kitty_ver[0], kitty_ver[1]) < (0, 46)
    )
    raw_distro = state.get('distro')
    distro = raw_distro if isinstance(raw_distro, str) else 'cachyos'
    plugin_dir = '/usr/share/zsh/plugins/' if distro in ('arch', 'cachyos') else '/usr/share/'

    wallpaper_bytes: dict[str, bytes] = {}
    wallpaper_dir = home / f'.local/share/{theme_id}-pigeons'
    for name in ('wallpaper.png', 'wallpaper-portrait.png'):
        data = resolve_wallpaper_source(home, theme_id, name, assets_root).read_bytes()
        wallpaper_bytes[name] = data
        atomic_write(wallpaper_dir / name, data, 0o644)

    scheme_bytes = b''
    for relative in sorted(THEMED_FILES):
        content = recolor(resolve_template(home, relative, assets_root), theme)
        out_rel = f'.local/share/color-schemes/{theme.scheme}.colors' if relative.endswith('IzzetPigeons.colors') else relative
        if relative.endswith('zshrc'):
            content = content.replace('/usr/share/zsh/plugins/', plugin_dir)
        if relative.endswith('izzet-pigeons.conf') and old_kitty:
            content = '\n'.join(
                line for line in content.splitlines()
                if not line.startswith(('window_title_bar', 'window_drag_tolerance'))
            ) + '\n'
        encoded = content.encode()
        if out_rel.endswith('.colors'):
            scheme_bytes = encoded
        atomic_write(home / out_rel, encoded, 0o644)

    if previous != theme_id and previous in THEMES:
        old_dir = home / f'.local/share/{previous}-pigeons'
        shutil.rmtree(old_dir, ignore_errors=True)
        (home / f'.local/share/color-schemes/{THEMES[previous].scheme}.colors').unlink(missing_ok=True)

    raw_qdbus = state.get('qdbus')
    qdbus = raw_qdbus if isinstance(raw_qdbus, str) else None
    applied_live = apply_live_session(home, theme_id, qdbus)
    update_persisted_login_files(home, theme_id, wallpaper_bytes, scheme_bytes, applied_live)
    state['theme'] = theme_id
    atomic_write(home / THEME_STATE, (json.dumps(state, indent=2) + '\n').encode(), 0o644)


def run_gui(home: Path, assets_root: Path | None) -> int:
    from PySide6.QtCore import QSize, Qt, QTimer
    from PySide6.QtGui import QIcon, QImageReader, QPixmap
    from PySide6.QtWidgets import (
        QAbstractItemView, QApplication, QHBoxLayout, QLabel, QListWidget, QListWidgetItem,
        QMessageBox, QPushButton, QVBoxLayout, QWidget,
    )

    app = QApplication(sys.argv)
    app.setApplicationDisplayName('Roost Theme')
    app.setDesktopFileName('roost-theme')

    window = QWidget()
    window.setWindowTitle('Roost Theme')
    window.resize(880, 620)
    layout = QVBoxLayout(window)

    active = current_theme(home)
    header = QLabel(
        '<b>Choose a desktop theme.</b> Updates your wallpaper and Plasma, Kitty, Rofi, Fish, Starship, and Fresh '
        'colors immediately—no logout required.'
    )
    header.setWordWrap(True)
    layout.addWidget(header)

    grid = QListWidget()
    grid.setViewMode(QListWidget.ViewMode.IconMode)
    grid.setIconSize(QSize(192, 108))
    grid.setSpacing(10)
    grid.setUniformItemSizes(True)
    grid.setResizeMode(QListWidget.ResizeMode.Adjust)
    grid.setMovement(QListWidget.Movement.Static)
    grid.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    layout.addWidget(grid)

    for index, (theme_id, theme) in enumerate(THEMES.items()):
        item = QListWidgetItem(f'{theme.faction}\n{theme.colors}')
        item.setData(Qt.ItemDataRole.UserRole, theme_id)
        item.setSizeHint(QSize(204, 150))
        item.setTextAlignment(Qt.AlignmentFlag.AlignHCenter)
        grid.addItem(item)
        if theme_id == active:
            grid.setCurrentRow(index)

    footer = QHBoxLayout()
    status = QLabel(f'Active theme: <b>{THEMES[active].name}</b>')
    apply_button = QPushButton('Apply Theme')
    close_button = QPushButton('Close')
    footer.addWidget(status, stretch=1)
    footer.addWidget(apply_button)
    footer.addWidget(close_button)
    layout.addLayout(footer)

    def load_thumbnails() -> None:
        for row in range(grid.count()):
            item = grid.item(row)
            assert item is not None
            tid = item.data(Qt.ItemDataRole.UserRole)
            try:
                path = resolve_wallpaper_source(home, tid, 'wallpaper.png', assets_root)
            except FileNotFoundError:
                continue
            reader = QImageReader(str(path))
            size = reader.size()
            if size.isValid():
                reader.setScaledSize(size.scaled(QSize(192, 108), Qt.AspectRatioMode.KeepAspectRatio))
            image = reader.read()
            if not image.isNull():
                item.setIcon(QIcon(QPixmap.fromImage(image)))
            QApplication.processEvents()

    def apply_selected() -> None:
        item = grid.currentItem()
        if item is None:
            return
        tid = item.data(Qt.ItemDataRole.UserRole)
        try:
            switch_theme(home, tid, assets_root)
        except (OSError, ValueError) as error:
            QMessageBox.critical(window, 'Roost Theme', str(error))
            return
        status.setText(f'Active theme: <b>{THEMES[tid].name}</b> — applied live')

    apply_button.clicked.connect(apply_selected)
    grid.itemDoubleClicked.connect(lambda _: apply_selected())
    close_button.clicked.connect(window.close)
    QTimer.singleShot(0, load_thumbnails)
    window.show()
    return app.exec()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('theme', nargs='?', choices=tuple(THEMES), help='Faction name to apply immediately')
    parser.add_argument('--list', action='store_true', help='List available themes and mark the active one')
    parser.add_argument('--gui', action='store_true', help='Open the graphical Roost Theme picker')
    parser.add_argument('--assets-root', type=Path, help='Optional path to Roost assets directory')
    args = parser.parse_args()
    home = Path.home()
    if args.list:
        active = current_theme(home)
        for theme_id, theme in THEMES.items():
            mark = '*' if theme_id == active else ' '
            print(f'{mark} {theme_id:<10} {theme.name:<18} ({theme.colors})')
        return
    if args.gui or (args.theme is None and not sys.stdin.isatty()):
        sys.exit(run_gui(home, args.assets_root))
    if args.theme is None:
        parser.print_help()
        return
    switch_theme(home, args.theme, args.assets_root)
    print(f'Applied {THEMES[args.theme].name} live.')


if __name__ == '__main__':
    main()
