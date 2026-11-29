"""Restore files from one explicit configuration backup while logged out of KDE."""
import json
import os
from pathlib import Path
import shutil
import sys

from common import LEGACY_STATES, STATE, migrate_state, require_offline, target
from themes import THEMES


def cleanup_switched_themes(home: Path, restored_existing: set[Path]) -> None:
    roost_installed = (home / '.config/roost/panel.js').is_file()
    active_theme: str | None = None
    state_path = home / '.config/roost/theme-state.json'
    if roost_installed and state_path.is_file():
        raw = json.loads(state_path.read_text())
        if isinstance(raw, dict) and isinstance(raw.get('theme'), str) and raw['theme'] in THEMES:
            active_theme = raw['theme']
    for theme_id, theme in THEMES.items():
        if roost_installed and (active_theme is None or theme_id == active_theme):
            continue
        scheme = home / f'.local/share/color-schemes/{theme.scheme}.colors'
        if scheme not in restored_existing:
            scheme.unlink(missing_ok=True)
        wallpaper_dir = home / f'.local/share/{theme_id}-pigeons'
        if not any(path.is_relative_to(wallpaper_dir) for path in restored_existing):
            shutil.rmtree(wallpaper_dir, ignore_errors=True)
    if not roost_installed:
        roost_share = home / '.local/share/roost'
        if not any(path.is_relative_to(roost_share) for path in restored_existing):
            shutil.rmtree(roost_share, ignore_errors=True)
        try:
            (home / '.config/roost').rmdir()
        except OSError:
            pass


def restore(home: Path, backup: Path) -> None:
    base = (home / STATE / 'backups').resolve()
    if backup.is_symlink() or backup.resolve().parent != base:
        raise ValueError(f'Expected a backup directly under {base}: {backup}')
    entries = json.loads((backup / 'manifest.json').read_text())
    if not isinstance(entries, list) or not entries:
        raise ValueError('Backup manifest must be a non-empty list.')
    paths: list[tuple[Path, Path, bool]] = []
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get('path'), str) or not isinstance(entry.get('existed'), bool):
            raise ValueError(f'Invalid backup entry: {entry!r}')
        path = target(home, entry['path'])
        saved = target(backup / 'files', entry['path'])
        if entry['existed'] and not saved.is_file():
            raise FileNotFoundError(f'Original backup file missing: {saved}')
        paths.append((path, saved, entry['existed']))
    # Restore is explicit: it replaces changes since installation, as documented.
    for path, saved, existed in paths:
        if existed:
            path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(saved, path)
        elif path.exists():
            path.unlink()
            parent = path.parent
            stop = {home, home / '.local/share', home / '.config', home / '.local/bin'}
            while parent not in stop and parent.is_relative_to(home):
                try:
                    parent.rmdir()
                except OSError:
                    break
                parent = parent.parent
    cleanup_switched_themes(home, {path for path, _, existed in paths if existed})
    print(f'Restored {len(paths)} managed paths from {backup}')


def main() -> None:
    require_offline()
    if os.geteuid() == 0:
        raise PermissionError('Run as your normal user, without sudo.')
    if len(sys.argv) != 2:
        raise ValueError('Usage: python scripts/restore.py BACKUP_DIRECTORY. This replaces subsequent changes to managed files.')
    home = Path.home()
    migrate_state(home)
    backup = Path(sys.argv[1]).absolute()
    for legacy_state in LEGACY_STATES:
        legacy = home / legacy_state
        if backup.is_relative_to(legacy):
            backup = home / STATE / backup.relative_to(legacy)
            break
    restore(home, backup)


if __name__ == '__main__':
    main()
