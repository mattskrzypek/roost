"""Faction colors shared by the Plasma, Kitty, Rofi, Fish, Zsh, Starship, and Fresh templates."""
import re
from typing import NamedTuple


class Theme(NamedTuple):
    faction: str
    colors: str
    background: str
    accent: str
    highlight: str
    tertiary: str | None

    @property
    def name(self) -> str:
        return f'{self.faction} Pigeons'

    @property
    def scheme(self) -> str:
        return f'{self.faction}Pigeons'


DEFAULT_THEME = 'izzet'
THEMES = {
    'izzet': Theme('Izzet', 'Blue / Red', '0B1020', '64ACFF', 'FF6973', None),
    'azorius': Theme('Azorius', 'White / Blue', '0C1423', '8FBBFF', 'E2EDFF', None),
    'boros': Theme('Boros', 'Red / White', '201317', 'FF8990', 'FFE7CC', None),
    'dimir': Theme('Dimir', 'Blue / Black', '0B101C', '84AEF5', '9ADBE8', None),
    'golgari': Theme('Golgari', 'Black / Green', '141B13', 'A5CC7F', 'DCD198', None),
    'gruul': Theme('Gruul', 'Red / Green', '1E1711', 'FA9A74', 'B8D586', None),
    'orzhov': Theme('Orzhov', 'White / Black', '17161C', 'E2D9EC', 'E6C892', None),
    'rakdos': Theme('Rakdos', 'Black / Red', '210C13', 'FF8096', 'FFB383', None),
    'selesnya': Theme('Selesnya', 'Green / White', '102019', 'A5DBA0', 'F6EBC7', None),
    'simic': Theme('Simic', 'Green / Blue', '0D1B24', '82DFC5', '9FCBFF', None),
    'bant': Theme('Bant', 'Green / White / Blue', '101F21', '9EDFAE', 'F5F0D9', '98CCFC'),
    'esper': Theme('Esper', 'White / Blue / Black', '111623', 'A4DAFA', 'E6EDF5', 'ADB4CB'),
    'grixis': Theme('Grixis', 'Blue / Black / Red', '140F21', 'A6B1FF', 'FF8180', 'B9AEC9'),
    'jund': Theme('Jund', 'Black / Red / Green', '231711', 'F89C75', 'B0CF87', 'B9B2A3'),
    'naya': Theme('Naya', 'Red / Green / White', '192018', 'A8D881', 'FFA38C', 'FFEDCA'),
    'abzan': Theme('Abzan', 'White / Black / Green', '1C1C15', 'F1D8A8', 'BCCF88', 'BDB5AA'),
    'jeskai': Theme('Jeskai', 'Blue / Red / White', '171B28', '92CCFF', 'FF9A80', 'F6EEE2'),
    'sultai': Theme('Sultai', 'Black / Green / Blue', '0B1D1C', '7BDCB7', '88BEF5', 'A9B5C5'),
    'mardu': Theme('Mardu', 'Red / White / Black', '21151A', 'FF928D', 'F7E8D4', 'C6ADAB'),
    'temur': Theme('Temur', 'Green / Blue / Red', '111F24', '8ED6AD', 'A2CDFF', 'F7A88B'),
}
THEMED_FILES = frozenset({
    '.config/coop-workstation/launcher.rasi',
    '.config/coop-workstation/starship.toml',
    '.config/coop-workstation/zshrc',
    '.config/kitty/izzet-pigeons.conf',
    '.config/fish/izzet-pigeons.fish',
    '.config/fish/izzet-pigeons.toml',
    '.config/fresh/themes/izzet-pigeons.json',
    '.local/share/color-schemes/IzzetPigeons.colors',
})


def rgb(value: str) -> tuple[int, int, int]:
    return int(value[:2], 16), int(value[2:4], 16), int(value[4:], 16)


def mix(base: str, tint: str, amount: float) -> str:
    return ''.join(f'{round(a + (b - a) * amount):02X}' for a, b in zip(rgb(base), rgb(tint)))


def recolor(content: str, theme: Theme) -> str:
    if theme == THEMES[DEFAULT_THEME]:
        return content
    base, accent, highlight = theme.background, theme.accent, theme.highlight
    palette = {
        '0B1020': base, '64ACFF': accent, 'FF6973': highlight,
        '10182B': mix(base, accent, .08), '182540': mix(base, accent, .16),
        '20385D': mix(base, accent, .23), '223C63': mix(base, accent, .25),
        '294C78': mix(base, accent, .33), '394867': mix(base, accent, .37),
        '1B262A': mix(base, accent, .13), 'A4B3CA': mix('ABADBA', accent, .20),
        '8494AF': mix('888C9A', accent, .20), '9CCAFF': mix(accent, 'FFFFFF', .28),
    }
    if theme.tertiary is not None:
        palette.update({'C5B9FF': theme.tertiary, 'F5C579': theme.tertiary,
                        'FFE1A1': mix(theme.tertiary, 'FFFFFF', .28)})
    triplets = {rgb(key): rgb(value) for key, value in palette.items()}
    colors = re.compile(r'(?<![\da-f])([0-9a-f]{6})(?![\da-f])|(\d{1,3}),( ?)(\d{1,3}), ?(\d{1,3})', re.I)

    def replace_color(match: re.Match[str]) -> str:
        if match[1] is not None:
            return palette.get(match[1].upper(), match[1])
        components = int(match[2]), int(match[4]), int(match[5])
        replacement = triplets.get(components)
        return (',' + match[3]).join(map(str, replacement)) if replacement else match[0]

    return ''.join(
        line if line.startswith(('ForegroundNegative=', 'color1 ', '    set -g fish_color_error '))
        else colors.sub(replace_color, line)
        for line in content.splitlines(keepends=True)
    ).replace('Izzet Pigeons', theme.name).replace('IzzetPigeons', theme.scheme)
