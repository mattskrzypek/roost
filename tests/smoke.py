"""Exercise fresh installation settings, repeat application and restoration in temporary homes."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from common import migrate_state
from configure import Desktop, ROOT, apply
from plan import resolve
from platforms import Host, qt_dbus, version
from software import catalog, expand
from upstream import download_fresh
from restore import restore
from themes import THEMES, rgb

def read(home: Path, name: str) -> str:
    return (home / name).read_text()

def check(fresh: Path, profile: str) -> None:
    categories, defaults, options = catalog(ROOT)
    plan = resolve(ROOT, Host('arch', 'cachyos', '', 'cachyos'), options, expand(categories, defaults[profile]))
    theme_id = 'izzet' if profile == 'pc' else 'jeskai'
    theme = THEMES[theme_id]
    native, flatpaks = plan.native, plan.flatpaks
    desktop = Desktop('cachyos', version('kwin_wayland'), version('kitty'), qt_dbus())
    assert ('steam' in native) == (profile == 'pc')
    assert ('org.expresslrs.ExpressLRSConfigurator' in flatpaks) == (profile == 'pc')
    with TemporaryDirectory(prefix=f'pigeondotfiles-{profile}-') as room:
        home = Path(room) / 'test home'
        home.mkdir()
        config = home / '.config'
        config.mkdir()
        source = config / 'kwinrc'
        source.write_text('[Compositing]\nSomeLocalValue=true\n')
        backup = apply(home, profile, set(native), fresh, desktop, {}, theme_id)
        assert 'SomeLocalValue=true' in source.read_text()
        assert 'Number=4' in source.read_text()
        assert 'Meta+Return' in read(home, '.config/kglobalshortcutsrc')
        assert 'coop-terminal.desktop' in read(home, '.config/kglobalshortcutsrc')
        assert f'/share/{theme_id}-pigeons/' in read(home, '.config/pigeondotfiles/panel.js')
        assert f'ColorScheme={theme.scheme}' in read(home, f'.local/share/color-schemes/{theme.scheme}.colors')
        assert f'background #{theme.background}' in read(home, '.config/kitty/izzet-pigeons.conf')
        assert f'fish_color_command {theme.accent}' in read(home, '.config/fish/izzet-pigeons.fish')
        assert f'blue = "#{theme.accent}"' in read(home, '.config/fish/izzet-pigeons.toml')
        assert f'"cursor": {list(rgb(theme.accent))}' in read(home, '.config/fresh/themes/izzet-pigeons.json')
        assert '@HOME@' not in read(home, '.config/kitty/workbench.kitty-session')
        assert (home / '.local/share/fresh-editor/fresh').stat().st_mode & 0o111
        for file in (home / '.local/share/applications').glob('*.desktop'):
            subprocess.run(['desktop-file-validate', str(file)], check=True)
        first = read(home, '.config/kitty/kitty.conf')
        apply(home, profile, set(native), fresh, desktop, {}, theme_id)
        assert first == read(home, '.config/kitty/kitty.conf'), 'Repeated applies must be idempotent'
        switched = apply(home, profile, set(native), fresh, desktop, {}, 'sultai')
        assert 'SultaiPigeons' in read(home, '.local/bin/pigeondotfiles-first-login')
        restore(home, switched)
        assert theme.scheme in read(home, '.local/bin/pigeondotfiles-first-login')
        assert not (home / '.local/share/sultai-pigeons/wallpaper.png').exists()
        restore(home, backup)
        assert source.read_text() == '[Compositing]\nSomeLocalValue=true\n'
        assert not (home / '.local/share/fresh-editor/fresh').exists()

def check_migration(fresh: Path) -> None:
    """A machine set up under the cachyosdotfiles name keeps its backups and loses only the old-name files."""
    desktop = Desktop('cachyos', version('kwin_wayland'), version('kitty'), qt_dbus())
    with TemporaryDirectory(prefix='pigeondotfiles-migrate-') as room:
        home = Path(room) / 'old home'
        old_state = home / '.local/state/cachyosdotfiles'
        (old_state / 'backups/settings-old').mkdir(parents=True)
        (old_state / 'backups/settings-old/manifest.json').write_text('[{"path": ".zshrc", "existed": false, "installed_sha256": ""}]\n')
        (old_state / 'desktop-applied').write_text('old revision\n')
        legacy = {'.config/autostart/cachyosdotfiles-first-login.desktop': '[Desktop Entry]\n',
                  '.local/bin/cachyosdotfiles-first-login': '#!/bin/sh\n',
                  '.config/cachyosdotfiles/panel.js': '// old\n'}
        for relative, content in legacy.items():
            (home / relative).parent.mkdir(parents=True, exist_ok=True)
            (home / relative).write_text(content)
        fish = home / '.config/fish/config.fish'
        fish.parent.mkdir(parents=True)
        fish.write_text('set -x KEEP me\n\n# BEGIN CACHYOSDOTFILES\nsource ~/.config/fish/izzet-pigeons.fish\n# END CACHYOSDOTFILES\n')
        backup = apply(home, 'thinkpad', set(), fresh, desktop, {}, 'izzet')
        state = home / '.local/state/pigeondotfiles'
        assert not old_state.exists() and (state / 'backups/settings-old/manifest.json').is_file()
        assert (state / 'desktop-applied').is_file()
        text = fish.read_text()
        assert 'CACHYOSDOTFILES' not in text and text.count('# BEGIN PIGEONDOTFILES') == 1 and 'set -x KEEP me' in text, text
        assert not any((home / relative).exists() for relative in legacy)
        assert not (home / '.config/cachyosdotfiles').exists()
        assert (home / '.config/autostart/pigeondotfiles-first-login.desktop').is_file()
        restore(home, backup)
        assert all((home / relative).read_text() == content for relative, content in legacy.items())
        assert 'CACHYOSDOTFILES' in fish.read_text()

        # Both names present: backups merge, and existing new-name files win.
        (old_state / 'backups/settings-second').mkdir(parents=True)
        (old_state / 'desktop-applied').write_text('stale\n')
        current = (state / 'desktop-applied').read_text()
        migrate_state(home)
        assert (state / 'backups/settings-second').is_dir() and (state / 'desktop-applied').read_text() == current
        assert (old_state / 'desktop-applied').is_file(), 'a conflicting old file is left in place, not overwritten'

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fresh', type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix='pigeondotfiles-release-') as room:
        fresh = args.fresh if args.fresh else download_fresh(ROOT, Path(room))
        for profile in ('pc', 'thinkpad'):
            check(fresh, profile)
        check_migration(fresh)

if __name__ == '__main__':
    main()
