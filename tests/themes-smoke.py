"""Verify every theme through the installer plan and rendered settings."""
import json
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import tomllib

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from configure import Desktop, ROOT, prepare
from themes import DEFAULT_THEME, THEMES, rgb


def main() -> None:
    fresh = Path(sys.argv[1]).resolve()
    desktop = Desktop('cachyos', (6, 8), (0, 46), 'qdbus6')
    profiles = ('pc', 'thinkpad')
    distros = ('cachyos', 'arch', 'debian', 'fedora')
    with TemporaryDirectory(prefix='pigeon-themes-') as room:
        home = Path(room)
        revisions: set[bytes] = set()
        for theme_id, theme in THEMES.items():
            files = prepare(home, 'thinkpad', set(), fresh, desktop, {}, theme_id)
            revisions.add(files['.config/cachyosdotfiles/desktop-revision'][0])
            panel = files['.config/cachyosdotfiles/panel.js'][0].decode()
            assert f'/share/{theme_id}-pigeons/' in panel, theme_id
            scheme = files[f'.local/share/color-schemes/{theme.scheme}.colors'][0].decode()
            assert f'BackgroundNormal={",".join(map(str, rgb(theme.background)))}\n' in scheme, theme_id
            kitty = files['.config/kitty/izzet-pigeons.conf'][0].decode().splitlines()
            assert f'background #{theme.background}' in kitty, theme_id
            assert f'active_tab_background #{theme.highlight}' in kitty, theme_id
            fish = files['.config/fish/izzet-pigeons.fish'][0].decode()
            assert f'fish_color_command {theme.accent}\n' in fish, theme_id
            prompt = tomllib.loads(files['.config/fish/izzet-pigeons.toml'][0].decode())['palettes']['izzet']
            assert prompt['blue'] == f'#{theme.accent}', theme_id
            editor = json.loads(files['.config/fresh/themes/izzet-pigeons.json'][0])
            assert editor['name'] == theme.name, theme_id
            assert editor['editor']['cursor'] == list(rgb(theme.accent)), theme_id
            if theme.tertiary is not None:
                assert prompt['gold'] == f'#{theme.tertiary}', theme_id
                assert editor['syntax']['type'] == list(rgb(theme.tertiary)), theme_id
                assert f'DecorationHover={",".join(map(str, rgb(theme.tertiary)))}\n' in scheme, theme_id
            for suffix in ('', '-portrait'):
                name = f'wallpaper{suffix}.png'
                art = files[f'.local/share/{theme_id}-pigeons/{name}'][0]
                assert art.startswith(b'\x89PNG\r\n\x1a\n'), (theme_id, name)
                width, height = struct.unpack('>II', art[16:24])
                if suffix:
                    assert (width, height) == (1080, 1920), theme_id
                else:
                    assert abs(width / height - 16 / 9) < 0.02, theme_id
            for distro in distros:
                for profile in profiles:
                    plan = subprocess.check_output(
                        ['bash', str(ROOT / 'install.sh'), '--distro', distro, '--profile', profile,
                         '--theme', theme_id, '--plan'], text=True,
                    )
                    assert f'Theme: {theme.name}\n' in plan, (theme_id, distro, profile)
        assert len(revisions) == len(THEMES)
        default_plan = subprocess.check_output(
            ['bash', str(ROOT / 'install.sh'), '--distro', 'cachyos', '--profile', 'pc', '--plan'], text=True,
        )
        assert f'Theme: {THEMES[DEFAULT_THEME].name}\n' in default_plan
    print(f'PASS: {len(THEMES)} theme renders and {len(THEMES) * len(distros) * len(profiles)} installer plans.')


if __name__ == '__main__':
    main()
