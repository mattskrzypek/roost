"""Stage the desktop profile from the GUI and apply it once at the next login, before plasmashell starts.

Plasma sources ~/.config/plasma-workspace/env/*.sh from startplasma before it starts the session. All
scripts share one /bin/sh, its stdout is parsed as environment variables, and its exit status is ignored,
so the hook writes nothing to stdout and never calls exit.
"""
from contextlib import contextmanager
import fcntl
import json
import os
import subprocess
from tempfile import mkdtemp
from pathlib import Path
import shlex
import shutil
import sys
from collections.abc import Callable, Iterator
from typing import TypedDict

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import STATE, migrate_state, require_offline
from configure import Desktop, ROOT, apply
from restore import restore
from themes import DEFAULT_THEME, THEMES

HOOK = '.config/plasma-workspace/env/roost-apply.sh'
LEGACY_HOOK = '.config/plasma-workspace/env/pigeondotfiles-apply.sh'
REPORT = '.config/autostart/roost-apply-report.desktop'
LEGACY_REPORT = '.config/autostart/pigeondotfiles-apply-report.desktop'


class Request(TypedDict):
    distro: str
    profile: str
    theme: str
    apps: list[str]
    login_shell: str | None
    desktop: dict[str, object]
    extras: dict[str, str]


def pending_dir(home: Path) -> Path:
    return home / STATE / 'pending'


def hook_text(home: Path) -> str:
    request = shlex.quote(str(pending_dir(home) / 'request.json'))
    log = shlex.quote(str(home / STATE / 'pending-apply.log'))
    script = shlex.quote(str(pending_dir(home) / 'runtime/scripts/pending.py'))
    hook = shlex.quote(str(home / HOOK))
    missing = shlex.quote('Skipped the queued desktop change: the staged installer no longer exists. Open Roost Installer again.')
    # Sourced by Plasma's shared /bin/sh: the hook must leave stdout and the shell state alone.
    return ('# Installed by the Roost GUI installer. pending.py removes it after one run.\n'
            f'if [ -f {request} ]; then\n'
            f'    if [ -f {script} ]; then\n'
            f'        /usr/bin/python3 -B {script} apply >>{log} 2>&1 </dev/null || true\n'
            '    else\n'
            f'        printf \'%s\\n\' {missing} >>{log} 2>/dev/null || true\n'
            f'        rm -f {hook} 2>/dev/null || true\n'
            '    fi\n'
            'fi\n')


def report_entry(root: Path) -> str:
    # Two layers: Exec quoting escapes \\ " ` $ inside double quotes, then the key-file string escape doubles
    # every backslash. A literal % must be written as %% so it is not read as a field code.
    quoted = str(root / 'scripts/pending.py')
    for character in ('\\', '"', '`', '$'):
        quoted = quoted.replace(character, '\\' + character)
    script = quoted.replace('\\', '\\\\').replace('%', '%%')
    return ('[Desktop Entry]\nType=Application\nName=Roost desktop setup result\n'
            f'Exec=/usr/bin/python3 -B "{script}" report\n'
            'X-KDE-autostart-phase=2\n')


@contextmanager
def locked(home: Path) -> Iterator[None]:
    """Serialize stage, restore and apply across installer windows and the login hook."""
    state = home / STATE
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    with (state / 'pending.lock').open('a') as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def publish(home: Path, request: dict[str, object], root: Path, fill: Callable[[Path], None] | None) -> Path:
    """Build the queue beside the old one, then swap it in, so a full disk never leaves a hook without a request."""
    target = pending_dir(home)
    with locked(home):
        building = Path(mkdtemp(prefix='pending-new-', dir=target.parent))
        hook = home / HOOK
        new_hook = hook.with_name(hook.name + '.new')
        old: Path | None = None
        try:
            shutil.copytree(root / 'scripts', building / 'runtime/scripts',
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
            if fill:
                fill(building)
            (building / 'request.json').write_text(json.dumps(request, indent=2) + '\n')
            hook.parent.mkdir(parents=True, exist_ok=True)
            new_hook.write_text(hook_text(home))
            if target.exists():
                old = Path(mkdtemp(prefix='pending-old-', dir=target.parent))
                target.rename(old / 'pending')
            building.rename(target)
            try:
                new_hook.replace(hook)
                (home / LEGACY_HOOK).unlink(missing_ok=True)
            except OSError:
                target.rename(building)
                raise
        except BaseException:
            if old is not None and (old / 'pending').exists():
                (old / 'pending').rename(target)
            raise
        finally:
            shutil.rmtree(building, ignore_errors=True)
            new_hook.unlink(missing_ok=True)
            if old is not None:
                shutil.rmtree(old, ignore_errors=True)
    return target


def stage(home: Path, request: Request, downloads: Path, root: Path) -> Path:
    """Copy verified downloads under the state directory and install the one-shot login hook."""
    if request['theme'] not in THEMES or request['profile'] not in ('pc', 'thinkpad'):
        raise ValueError(f'Invalid staged request: {request!r}')

    def fill(folder: Path) -> None:
        runtime = folder / 'runtime'
        assets = runtime / 'assets'
        shutil.copytree(downloads, folder / 'downloads', ignore=shutil.ignore_patterns('*.tar', '*.tar.*'))
        shutil.copytree(root / 'assets/home', assets / 'home', ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        if (root / 'private/overlay.json').is_file():
            (runtime / 'private').mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / 'private/overlay.json', runtime / 'private/overlay.json')
        if (root / 'private/assets/home').is_dir():
            shutil.copytree(root / 'private/assets/home', runtime / 'private/assets/home',
                            ignore=shutil.ignore_patterns('__pycache__', '*.pyc'))
        if request['theme'] != DEFAULT_THEME:
            theme = Path('themes') / request['theme']
            shutil.copytree(root / 'assets' / theme, assets / theme)

    return publish(home, dict(request), root, fill)


def clear(home: Path) -> None:
    (home / HOOK).unlink(missing_ok=True)
    (home / LEGACY_HOOK).unlink(missing_ok=True)
    shutil.rmtree(pending_dir(home), ignore_errors=True)


def stage_restore(home: Path, backup: Path, root: Path) -> None:
    """Queue an explicit backup for restoration at the next login, when Plasma is not yet running."""
    base = (home / STATE / 'backups').resolve()
    if backup.is_symlink() or backup.resolve().parent != base or not (backup / 'manifest.json').is_file():
        raise ValueError(f'Expected a backup directly under {base}: {backup}')
    publish(home, {'action': 'restore', 'backup': str(backup)}, root, None)


def staged_desktop(distro: str, values: object) -> Desktop:
    """Rebuild the Desktop probed during installation. The login hook must not start session programs."""
    def numbers(value: object) -> tuple[int, ...]:
        if not isinstance(value, list) or len(value) != 3 or any(type(part) is not int or part < 0 for part in value):
            raise ValueError(f'Invalid staged version {value!r}. Open Roost Installer and install again.')
        return tuple(value)
    if not isinstance(values, dict) or not isinstance(values.get('qdbus'), str) or not values['qdbus'].startswith('/'):
        raise ValueError('Missing staged desktop versions. Open Roost Installer and install again.')
    return Desktop(distro, numbers(values.get('kwin')), numbers(values.get('kitty')), values['qdbus'])


def apply_pending(home: Path) -> dict[str, object]:
    """Apply or restore the staged request once. The hook goes first so a failure never repeats each login."""
    with locked(home):
        return _apply_pending(home)


def _apply_pending(home: Path) -> dict[str, object]:
    (home / HOOK).unlink(missing_ok=True)
    (home / LEGACY_HOOK).unlink(missing_ok=True)
    folder = pending_dir(home)
    result = home / STATE / 'pending-result.json'
    runtime = folder / 'runtime'
    # Older queues ran directly from the checkout and have no runtime directory.
    report_root = runtime if runtime.is_dir() else ROOT
    action = 'apply'
    outcome: dict[str, object] = {'ok': False, 'action': action, 'error': 'Desktop setup was interrupted.'}
    try:
        request = json.loads((folder / 'request.json').read_text())
        action = 'restore' if request.get('action') == 'restore' else 'apply'
        outcome['action'] = action
        if action == 'restore':
            restore(home, Path(request['backup']))
            backup = Path(request['backup'])
        else:
            downloads = folder / 'downloads'
            extras = {relative: downloads / name for relative, name in request['extras'].items()}
            backup = apply(home, request['profile'], set(request['apps']), downloads / 'fresh',
                           staged_desktop(request['distro'], request.get('desktop')), extras, request['theme'])
            if request['login_shell'] is not None:
                (backup / 'login-shell').write_text(request['login_shell'] + '\n')
            if report_root == runtime:
                shutil.rmtree(downloads)
                shutil.rmtree(runtime / 'assets')
                shutil.rmtree(runtime / 'private', ignore_errors=True)
        if report_root == runtime:
            (folder / 'request.json').unlink()
        else:
            shutil.rmtree(folder)
        outcome = {'ok': True, 'action': action, 'backup': str(backup)}
    except Exception as error:
        # The failed request stays in pending/ without a hook; the installer reports it as not completed.
        outcome = {'ok': False, 'action': action, 'error': f'{type(error).__name__}: {error}'}
        raise
    finally:
        result.parent.mkdir(parents=True, exist_ok=True)
        result.write_text(json.dumps(outcome) + '\n')
        entry = home / REPORT
        entry.parent.mkdir(parents=True, exist_ok=True)
        entry.write_text(report_entry(report_root))
    return outcome


def notify(summary: str, body: str) -> None:
    """A Plasma notification stays visible even when Welcome Center or session restore takes focus."""
    if not shutil.which('gdbus'):
        return
    subprocess.run(['gdbus', 'call', '--session', '--dest', 'org.freedesktop.Notifications',
                    '--object-path', '/org/freedesktop/Notifications', '--method', 'org.freedesktop.Notifications.Notify',
                    'Roost Installer', '0', 'system-software-install', summary, body, '[]', '{}', '0'],
                   check=False, capture_output=True, timeout=10)


def report(home: Path) -> None:
    """Show the one-time result dialog after Plasma has started, then remove its autostart entry."""
    with locked(home):
        (home / REPORT).unlink(missing_ok=True)
        (home / LEGACY_REPORT).unlink(missing_ok=True)
        path = home / STATE / 'pending-result.json'
        if not path.is_file():
            return
        outcome = json.loads(path.read_text())
        path.unlink()
        folder = pending_dir(home)
        if folder.is_dir() and not (folder / 'request.json').exists():
            shutil.rmtree(folder)
    log = home / STATE / 'pending-apply.log'
    if outcome.get('ok'):
        summary = 'Roost desktop restored' if outcome.get('action') == 'restore' else 'Roost desktop ready'
        notify(summary, f'Backup: {outcome["backup"]}')
    else:
        notify('Roost desktop setup failed', f'{outcome.get("error")} Details: {log}')
    from PySide6.QtWidgets import QApplication, QMessageBox
    app = QApplication([])
    if outcome.get('ok') and outcome.get('action') == 'restore':
        QMessageBox.information(None, 'Roost desktop restored',
                                f'Your previous settings were restored from:\n{outcome["backup"]}')
    elif outcome.get('ok'):
        QMessageBox.information(None, 'Roost desktop ready',
                                'Your desktop profile was applied. To undo it, open Roost Installer '
                                f'and choose Restore previous settings.\n\nBackup: {outcome["backup"]}')
    else:
        QMessageBox.critical(None, 'Roost desktop setup failed',
                             f'{outcome.get("error")}\n\n' + (
                                 'The restore stopped partway, so some settings files may already be restored. '
                                 'Open Roost Installer and restore the same backup again.'
                                 if outcome.get('action') == 'restore' else
                                 'Changed settings files were rolled back. Your packages stay installed.')
                             + f'\n\nDetails are in {log}')
    app.quit()


def main() -> None:
    action = sys.argv[1] if len(sys.argv) == 2 else ''
    home = Path.home()
    migrate_state(home)
    if action == 'apply':
        require_offline()
        print(f'Applying staged request from {pending_dir(home)}', flush=True)
        outcome = apply_pending(home)
        print(f'Done: {outcome}', flush=True)
    elif action == 'report':
        report(home)
    else:
        raise SystemExit('Usage: pending.py apply|report')


if __name__ == '__main__':
    if os.geteuid() == 0:
        raise SystemExit('Run as your normal user.')
    main()
