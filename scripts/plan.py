"""Translate a selected application list into native, Flatpak, AUR and manual work."""
import json
from pathlib import Path
import re
from typing import NamedTuple

from common import manifest_dir
from platforms import Host
from software import App, string_list


class Plan(NamedTuple):
    native: list[str]
    flatpaks: list[str]
    aur: list[str]
    manual: list[tuple[str, str]]
    assets: list[str]


class Mapping(NamedTuple):
    same: set[str]
    native: dict[str, list[str]]
    flatpak: dict[str, str]
    assets: dict[str, str]


def text_map(value: object) -> dict[str, str]:
    if not isinstance(value, dict) or any(
        not isinstance(key, str) or not isinstance(item, str) or not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._+-]*', item)
        for key, item in value.items()
    ):
        raise ValueError(f'Expected a map of application IDs: {value!r}')
    return dict(value)


def mapping(root: Path, host: Host) -> Mapping:
    raw = json.loads((manifest_dir(root) / 'platform-packages.json').read_text())
    family = host.distribution if host.distribution in raw else host.package_distribution
    values = raw[family]
    if not isinstance(values, dict) or not isinstance(values.get('native', {}), dict):
        raise ValueError(f'Invalid package mapping for {family}')
    names = {key: string_list(items) for key, items in values.get('native', {}).items()}
    same = set(string_list(values.get('same', [])))
    if any(not re.fullmatch(r'[a-zA-Z0-9][a-zA-Z0-9._+-]*', name) for name in
           same | {name for items in names.values() for name in items}):
        raise ValueError(f'Invalid native package name in {family}')
    flatpaks = text_map(values.get('flatpak', {}))
    assets = text_map(values.get('assets', {}))
    all_names = [*same, *names, *flatpaks, *assets]
    if len(all_names) != len(set(all_names)):
        raise ValueError(f'App IDs with multiple sources in {family}')
    return Mapping(same, names, flatpaks, assets)


def source(host: Host, packages: Mapping, key: str, app: App) -> tuple[str, list[str]]:
    if app.channel == 'manual':
        return 'manual setup', [app.instructions]
    if app.channel == 'flatpak':
        return 'Flatpak', [key]
    if key in packages.flatpak:
        return 'Flatpak', [packages.flatpak[key]]
    if app.channel == 'aur' and host.family == 'arch':
        return 'AUR', [key]
    if key in packages.assets:
        return 'pinned download', [packages.assets[key]]
    if key in packages.native:
        return 'native', packages.native[key]
    if app.channel == 'native' and (host.package_distribution == 'cachyos' or key in packages.same):
        return 'native', [key]
    if app.category == 'core':
        raise ValueError(f'Missing required {host.distribution} mapping for {key}')
    return 'manual setup', [f'Install from its publisher or a source you trust for {host.distribution}.']


def resolve(root: Path, host: Host, options: dict[str, App], selected: set[str]) -> Plan:
    packages = mapping(root, host)
    core = {key for key, app in options.items() if app.category == 'core'}
    native: set[str] = set()
    flatpaks: set[str] = set()
    aur: set[str] = set()
    manual: list[tuple[str, str]] = []
    assets = {'fresh'}
    destinations = {'native': native, 'Flatpak': flatpaks, 'AUR': aur, 'pinned download': assets}
    for key in sorted(core | selected):
        app = options[key]
        channel, targets = source(host, packages, key, app)
        if channel == 'manual setup':
            manual.append((app.label, targets[0]))
        else:
            destinations[channel].update(targets)
    if flatpaks:
        native.add('flatpak')
    if aur:
        native.add('base-devel')
        if host.package_distribution == 'cachyos':
            native.add('yay')
    return Plan(sorted(native), sorted(flatpaks), sorted(aur), manual, sorted(assets))
