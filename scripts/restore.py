"""Restore files from one explicit configuration backup while logged out of KDE."""
import json
import os
from pathlib import Path
import shutil
import sys
from common import LEGACY_STATE, migrate_state, require_offline, target


def restore(home: Path, backup: Path) -> None:
    base = (home / '.local/state/pigeondotfiles/backups').resolve()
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
    legacy = home / LEGACY_STATE
    if backup.is_relative_to(legacy):  # a backup path printed before the rename
        backup = home / '.local/state/pigeondotfiles' / backup.relative_to(legacy)
    restore(home, backup)


if __name__ == '__main__':
    main()
