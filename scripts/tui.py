"""Full-screen configuration for the Pigeon desktop installer."""
import curses
from collections.abc import Callable
from textwrap import wrap

from plan import Plan
from software import App
from themes import THEMES

BACK = -1
BLUE = 1
RED = 2
ACTIVE = 3
ENTER = (10, 13, curses.KEY_ENTER)


def colors() -> None:
    if curses.has_colors():
        curses.start_color()
        curses.use_default_colors()
        blue = 75 if curses.COLORS >= 256 else curses.COLOR_CYAN
        red = 203 if curses.COLORS >= 256 else curses.COLOR_RED
        curses.init_pair(BLUE, blue, -1)
        curses.init_pair(RED, red, -1)
        curses.init_pair(ACTIVE, curses.COLOR_BLACK, blue)


def style(pair: int, plain: int) -> int:
    return curses.color_pair(pair) | curses.A_BOLD if curses.has_colors() else plain


def draw(screen: curses.window, y: int, x: int, line: str, ink: int) -> None:
    height, width = screen.getmaxyx()
    if 0 <= y < height - 1 and 0 <= x < width - 1:
        screen.addnstr(y, x, line, width - x - 1, ink)


def menu(screen: curses.window, context: str, title: str, detail: str, rows: list[str],
         hint: str, cursor: int, accept: tuple[int, ...]) -> tuple[int, int]:
    offset = 0
    while True:
        height, width = screen.getmaxyx()
        screen.erase()
        if height < 12 or width < 42:
            draw(screen, 0, 0, 'Terminal too small. Resize or press Esc.', curses.A_BOLD)
            screen.refresh()
            if screen.getch() == 27:
                return BACK, cursor
            continue
        x = max(2, (width - 86) // 2)
        rule = '-' * min(84, width - x - 2)
        draw(screen, 1, x, '>>  PIGEON DESKTOP', style(BLUE, curses.A_BOLD))
        draw(screen, 2, x, context, style(RED, curses.A_BOLD))
        draw(screen, 3, x, rule, curses.A_DIM)
        draw(screen, 4, x, title, curses.A_BOLD)
        draw(screen, 5, x, detail, curses.A_NORMAL)
        capacity = height - 11
        offset = max(0, min(offset, cursor), cursor - capacity + 1)
        for index, row in enumerate(rows[offset:offset + capacity], offset):
            active = index == cursor
            ink = style(ACTIVE, curses.A_REVERSE) if active else curses.A_NORMAL
            draw(screen, 7 + index - offset, x, (' > ' if active else '   ') + row, ink)
        draw(screen, height - 4, x, rule, curses.A_DIM)
        draw(screen, height - 3, x, hint, curses.A_NORMAL)
        if len(rows) > capacity:
            draw(screen, height - 2, x, f'{cursor + 1}/{len(rows)}  |  PgUp / PgDn', curses.A_DIM)
        screen.refresh()

        key = screen.getch()
        if key in accept:
            return key, cursor
        if key in (27, ord('q')):
            return BACK, cursor
        if key in (curses.KEY_UP, ord('k')):
            cursor = max(0, cursor - 1)
        elif key in (curses.KEY_DOWN, ord('j')):
            cursor = min(len(rows) - 1, cursor + 1)
        elif key == curses.KEY_PPAGE:
            cursor = max(0, cursor - capacity)
        elif key == curses.KEY_NPAGE:
            cursor = min(len(rows) - 1, cursor + capacity)
        elif key == curses.KEY_HOME:
            cursor = 0
        elif key == curses.KEY_END:
            cursor = len(rows) - 1


def edit_group(screen: curses.window, label: str, options: dict[str, App],
               channels: dict[str, str], keys: list[str], selected: set[str]) -> set[str]:
    result = set(selected)
    cursor = 0
    while True:
        rows = [f'[{"x" if key in result else " "}] {options[key].label}  /  {channels[key]}' for key in keys]
        key, cursor = menu(screen, '04 / APPLICATIONS', label.replace('-', ' ').title(),
                           f'{len(result.intersection(keys))} of {len(keys)} selected', rows,
                           'Space toggle  a all  n none  Enter / Esc back', cursor,
                           (*ENTER, ord(' '), ord('a'), ord('n')))
        if key in (BACK, *ENTER):
            return result
        if key == ord(' '):
            result.symmetric_difference_update({keys[cursor]})
        elif key == ord('a'):
            result.update(keys)
        elif key == ord('n'):
            result.difference_update(keys)


def select_apps(screen: curses.window, options: dict[str, App], channels: dict[str, str],
                selected: set[str]) -> set[str] | None:
    result = set(selected)
    labels = sorted({app.category for app in options.values()} - {'core'})
    groups = {label: sorted(key for key, app in options.items() if app.category == label) for label in labels}
    cursor = 0
    while True:
        rows = ['Review installation'] + [
            f'{label.replace("-", " ").title():<24} {len(result.intersection(groups[label])):>2}/{len(groups[label])}'
            for label in labels
        ]
        key, cursor = menu(screen, '04 / APPLICATIONS', 'Choose optional software',
                           f'{len(result)} optional apps selected  /  Core tools are included',
                           rows, 'Up / Down move  Enter open  Esc back', cursor, ENTER)
        if key == BACK:
            return None
        if cursor == 0:
            return result
        label = labels[cursor - 1]
        result = edit_group(screen, label, options, channels, groups[label], result)


def review(screen: curses.window, platform: str, profile: str, theme_id: str, plan: Plan, shell: str) -> bool:
    sections: list[tuple[str, list[str]]] = [
        ('Native packages', plan.native),
        ('Flatpaks', plan.flatpaks),
        ('AUR packages', plan.aur),
        ('Pinned downloads', plan.assets),
        ('Manual setup', [f'{label}: {instructions}' for label, instructions in plan.manual]),
    ]
    rows = ['Continue to package checks', 'Back'] + [f'{name:<23} {len(items)}' for name, items in sections]
    cursor = 0
    while True:
        key, cursor = menu(screen, '05 / REVIEW', 'Review the installation',
                           f'{platform}  /  {profile}  /  {THEMES[theme_id].name}', rows,
                           f'Enter inspect  Esc back  |  Shell: {shell}', cursor, ENTER)
        if key == BACK or cursor == 1:
            return False
        if cursor == 0:
            return True
        name, items = sections[cursor - 2]
        width = max(28, min(80, screen.getmaxyx()[1] - 8))
        lines = [line for item in items for line in wrap(item, width=width, subsequent_indent='  ')]
        menu(screen, '05 / REVIEW', name, 'Package managers will show their own confirmations.',
             lines or ['None selected'], 'Up / Down move  Enter / Esc back', 0, ENTER)


def configure(screen: curses.window, platform: str, profile: str | None, theme_id: str | None,
              options: dict[str, App],
              channels: dict[str, str], initial: Callable[[str], set[str]],
              editable: bool, build_plan: Callable[[set[str]], Plan], shell: str) -> tuple[str, str, set[str]]:
    colors()
    key, _ = menu(screen, '01 / DISTRO', 'Confirm the installed distribution',
                  'Set up the desktop on this machine.', [platform],
                  'Enter continue  Esc cancel', 0, ENTER)
    if key == BACK:
        raise SystemExit('Cancelled before installation.')

    profiles = ['pc', 'thinkpad']
    theme_ids = list(THEMES)
    theme_rows = [f'{theme.faction:<11} {theme.colors}' for theme in THEMES.values()]
    theme_cursor = 0
    cursor = profiles.index(profile) if profile else 0
    while True:
        if profile is None:
            key, cursor = menu(screen, '02 / DEVICE', 'Choose a profile',
                               'Pick the default app set for this device.',
                               ['PC        Everyday, development, gaming, CAD / FPV',
                                'ThinkPad  Everyday and development'],
                               'Up / Down move  Enter choose  Esc cancel', cursor, ENTER)
            if key == BACK:
                raise SystemExit('Cancelled before installation.')
        chosen = profile or profiles[cursor]
        selected = initial(chosen)
        while True:
            if theme_id is None:
                key, theme_cursor = menu(screen, '03 / THEME', 'Choose a desktop theme',
                                         'Applies to Plasma, Kitty, Fish and Fresh.', theme_rows,
                                         'Up / Down move  Enter choose  Esc back', theme_cursor, ENTER)
                if key == BACK:
                    if profile:
                        raise SystemExit('Cancelled before installation.')
                    break
            chosen_theme = theme_id or theme_ids[theme_cursor]
            while True:
                if editable:
                    edited = select_apps(screen, options, channels, selected)
                    if edited is None:
                        break
                    selected = edited
                if review(screen, platform, chosen, chosen_theme, build_plan(selected), shell):
                    return chosen, chosen_theme, selected
                if not editable:
                    break
            if theme_id is not None:
                if profile:
                    raise SystemExit('Cancelled before installation.')
                break
