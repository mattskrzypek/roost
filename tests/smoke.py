"""Exercise fresh installation settings, repeat application and restoration in temporary homes."""
import argparse
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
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
    plan = resolve(ROOT, Host('arch', 'cachyos', ''), options, expand(categories, defaults[profile]))
    theme_id = 'izzet' if profile == 'pc' else 'jeskai'
    theme = THEMES[theme_id]
    native, flatpaks = plan.native, plan.flatpaks
    desktop = Desktop('cachyos', version('kwin_wayland'), version('kitty'), qt_dbus())
    assert ('steam' in native) == (profile == 'pc')
    assert ('org.expresslrs.ExpressLRSConfigurator' in flatpaks) == (profile == 'pc')
    with TemporaryDirectory(prefix=f'cachyosdotfiles-{profile}-') as room:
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
        assert f'/share/{theme_id}-pigeons/' in read(home, '.config/cachyosdotfiles/panel.js')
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
        assert 'SultaiPigeons' in read(home, '.local/bin/cachyosdotfiles-first-login')
        restore(home, switched)
        assert theme.scheme in read(home, '.local/bin/cachyosdotfiles-first-login')
        assert not (home / '.local/share/sultai-pigeons/wallpaper.png').exists()
        restore(home, backup)
        assert source.read_text() == '[Compositing]\nSomeLocalValue=true\n'
        assert not (home / '.local/share/fresh-editor/fresh').exists()

def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fresh', type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(prefix='cachyosdotfiles-release-') as room:
        fresh = args.fresh if args.fresh else download_fresh(ROOT, Path(room))
        for profile in ('pc', 'thinkpad'):
            check(fresh, profile)

if __name__ == '__main__':
    main()
