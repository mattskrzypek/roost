"""Application choices and their installation channels."""
from collections.abc import Sequence
import json
from pathlib import Path
import re
from typing import NamedTuple, TypedDict

from common import manifest_dir


class Category(TypedDict):
    native: list[str]
    flatpak: list[str]
    aur: list[str]


class App(NamedTuple):
    category: str
    channel: str
    label: str
    instructions: str


def string_list(value: object) -> list[str]:
    if not isinstance(value, list):
        raise ValueError(f'Expected a list, got {value!r}')
    result: list[str] = []
    for entry in value:
        if not isinstance(entry, str) or not entry:
            raise ValueError(f'Expected a nonempty name, got {entry!r}')
        result.append(entry)
    return result


def catalog(root: Path) -> tuple[dict[str, Category], dict[str, list[str]], dict[str, App]]:
    manifests = manifest_dir(root)
    apps = json.loads((manifests / 'apps.json').read_text())
    profiles = json.loads((root / 'manifests/profiles.json').read_text())
    manual = json.loads((manifests / 'manual-apps.json').read_text())
    if not isinstance(apps, dict) or 'core' not in apps or not isinstance(profiles, dict) or not isinstance(manual, dict):
        raise ValueError('Invalid application or profile manifest')
    categories: dict[str, Category] = {}
    options: dict[str, App] = {}
    for name, contents in apps.items():
        if not isinstance(contents, dict):
            raise ValueError(f'Invalid application category: {name}')
        category: Category = {
            'native': string_list(contents.get('native', [])),
            'flatpak': string_list(contents.get('flatpak', [])),
            'aur': string_list(contents.get('aur', [])),
        }
        categories[name] = category
        for channel in ('native', 'flatpak', 'aur'):
            for key in category[channel]:
                if key in options:
                    raise ValueError(f'Duplicate app ID {key!r}')
                options[key] = App(name, channel, key, '')
    for key, details in manual.items():
        values = string_list(details)
        if len(values) != 2 or key in options:
            raise ValueError(f'Invalid or duplicate manual app {key!r}')
        options[key] = App('manual-setup', 'manual', values[0], values[1])
    if any(not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9@._+-]*', key) for key in options):
        raise ValueError('Invalid package or application ID in catalog')
    defaults = {name: string_list(items) for name, items in profiles.items()}
    if set(defaults) != {'pc', 'thinkpad'}:
        raise ValueError('Expected pc and thinkpad profiles')
    for names in defaults.values():
        if 'core' in names or set(names) - categories.keys():
            raise ValueError(f'Unknown optional profile categories: {names}')
    return categories, defaults, options


def expand(categories: dict[str, Category], names: Sequence[str]) -> set[str]:
    invalid = set(names) - categories.keys()
    if invalid or 'core' in names:
        raise ValueError(f'Unknown or non-optional categories: {sorted(invalid or {"core"})}')
    return {app for name in names for channel in ('native', 'flatpak', 'aur') for app in categories[name][channel]}


def validate(options: dict[str, App], choices: set[str]) -> set[str]:
    invalid = choices - options.keys()
    if invalid:
        raise ValueError(f'Unknown or retired application IDs: {", ".join(sorted(invalid))}')
    required = {key for key in choices if options[key].category == 'core'}
    if required:
        raise ValueError(f'Core applications are always included: {", ".join(sorted(required))}')
    return choices


def checklist(options: dict[str, App], selected: set[str], sources: dict[str, str]) -> set[str]:
    groups = sorted({app.category for app in options.values()} - {'core'})
    current = set(selected)
    while True:
        print('\nApplications. Choose a category, press Enter to preview, or q to quit.')
        for index, name in enumerate(groups, 1):
            keys = {key for key, app in options.items() if app.category == name}
            print(f'  {index:2}. {name:<25} [{len(current & keys)}/{len(keys)}]')
        answer = input('Category: ').strip()
        if not answer:
            return current
        if answer == 'q':
            raise SystemExit('Cancelled before installation.')
        if not answer.isdecimal() or not 1 <= int(answer) <= len(groups):
            print('Enter a category number, Enter, or q.')
            continue
        group = groups[int(answer) - 1]
        keys = sorted(key for key, app in options.items() if app.category == group)
        while True:
            for index, key in enumerate(keys, 1):
                mark = 'x' if key in current else ' '
                app = options[key]
                print(f'  [{mark}] {index:2}. {app.label} ({sources[key]})')
            action = input('Numbers to toggle, + all, - none, Enter back: ').split()
            if not action:
                break
            if action == ['+']:
                current.update(keys)
            elif action == ['-']:
                current.difference_update(keys)
            elif all(item.isdecimal() and 1 <= int(item) <= len(keys) for item in action):
                current.symmetric_difference_update(keys[int(item) - 1] for item in set(action))
            else:
                print('Enter space-separated app numbers, +, -, or Enter.')
