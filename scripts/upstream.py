"""Verify pinned archives and stage only their named members."""
import json
from pathlib import Path
import re
import shutil
import ssl
import subprocess
import tarfile
import time
from urllib.error import URLError
from urllib.request import urlopen
import warnings

from common import digest


def check_download(url: str, checksum: str, archive: Path) -> None:
    if not url.startswith('https://github.com/') or not re.fullmatch(r'[a-f0-9]{64}', checksum):
        raise ValueError(f'Invalid pinned release metadata for {url}')
    context = ssl.create_default_context()
    for attempt in range(4):
        try:
            with urlopen(url, timeout=30, context=context) as response, archive.open('wb') as output:
                if not response.geturl().startswith('https://'):
                    raise ValueError(f'Pinned download redirected outside HTTPS: {response.geturl()}')
                shutil.copyfileobj(response, output, length=1024 * 1024)
            break
        except (URLError, TimeoutError, OSError) as error:
            if attempt == 3:
                raise
            warnings.warn(f'Download attempt {attempt + 1} failed for {url}: {error}. Retrying.',
                          RuntimeWarning, stacklevel=2)
            time.sleep(attempt + 1)
    if digest(archive) != checksum:
        raise ValueError(f'Upstream release SHA-256 mismatch for {url}')


def extract_members(
    archive: Path,
    members: dict[str, str],
    directory: Path,
    prefixes: dict[str, str] | None = None,
) -> dict[str, Path]:
    result: dict[str, Path] = {}
    with tarfile.open(archive, 'r:*') as bundle:
        expanded = dict(members)
        if prefixes:
            for item in bundle.getmembers():
                if not item.isfile():
                    continue
                if item.name.startswith('/') or '..' in Path(item.name).parts:
                    raise ValueError(f'Unsafe member path inside {archive.name}: {item.name}')
                for archive_prefix, dest_prefix in prefixes.items():
                    if item.name.startswith(archive_prefix):
                        suffix = item.name.removeprefix(archive_prefix)
                        if suffix:
                            expanded[item.name] = dest_prefix.rstrip('/') + '/' + suffix
        for name, destination in expanded.items():
            if destination.startswith('/') or '..' in Path(destination).parts:
                raise ValueError(f'Unsafe destination path: {destination}')
            member = bundle.getmember(name)
            if not member.isfile():
                raise ValueError(f'Expected a regular file inside {archive.name}: {name}')
            source = bundle.extractfile(member)
            if source is None:
                raise ValueError(f'Cannot read {archive.name} member {name}')
            staged = directory / 'files' / destination if '/' in destination else directory / destination
            staged.parent.mkdir(parents=True, exist_ok=True)
            with source, staged.open('xb') as output:
                shutil.copyfileobj(source, output)
            staged.chmod(0o755 if (member.mode & 0o111) else 0o644)
            result[destination] = staged
    return result


def download_fresh(root: Path, directory: Path) -> Path:
    manifest = json.loads((root / 'manifests/fresh.json').read_text())
    version, asset, checksum = (manifest[key] for key in ('version', 'asset', 'sha256'))
    if (not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version)
            or asset != 'fresh-editor-x86_64-unknown-linux-musl.tar.gz'):
        raise ValueError('Invalid pinned Fresh release manifest')
    archive = directory / asset
    check_download(f'https://github.com/sinelaw/fresh/releases/download/v{version}/{asset}', checksum, archive)
    prefix = asset.removesuffix('.tar.gz')
    extract_members(archive, {f'{prefix}/{name}': name for name in ('fresh', 'install-receipt.toml', 'LICENSE')}, directory)
    binary = directory / 'fresh'
    binary.chmod(0o755)
    if subprocess.check_output([str(binary), '--version'], text=True).strip() != f'fresh {version}':
        raise ValueError(f'Fresh binary does not report pinned version {version}')
    return binary


def load_upstream_metadata(root: Path) -> dict[str, dict[str, object]]:
    metadata: dict[str, dict[str, object]] = json.loads((root / 'manifests/upstream.json').read_text())
    private_upstream = root / 'private/manifests/upstream.json'
    if private_upstream.is_file():
        extra = json.loads(private_upstream.read_text())
        if not isinstance(extra, dict):
            raise ValueError('Expected an object in private/manifests/upstream.json')
        metadata.update(extra)
    return metadata


def download_extras(root: Path, directory: Path, assets: list[str]) -> dict[str, Path]:
    metadata = load_upstream_metadata(root)
    font_files = [f'JetBrainsMonoNerdFont{family}-{style}.ttf'
                  for family in ('', 'Mono') for style in ('Regular', 'Bold', 'Italic', 'BoldItalic')]
    default_recipes: dict[str, dict[str, str]] = {
        'starship': {'starship': '.local/bin/starship'},
        'nerd-font': {name: f'.local/share/fonts/izzet-pigeons/{name}' for name in [*font_files, 'OFL.txt']},
    }
    extras: dict[str, Path] = {}
    for asset in sorted(set(assets) - {'fresh'}):
        manifest = metadata[asset]
        url, sha256 = manifest.get('url'), manifest.get('sha256')
        if not isinstance(url, str) or not isinstance(sha256, str):
            raise ValueError(f'Invalid upstream manifest for {asset}')
        raw_members = manifest.get('members')
        members = dict(raw_members) if isinstance(raw_members, dict) else default_recipes[asset]
        raw_prefixes = manifest.get('prefixes')
        prefixes = dict(raw_prefixes) if isinstance(raw_prefixes, dict) else None
        stage = directory / asset
        stage.mkdir()
        archive = stage / 'release.tar'
        check_download(url, sha256, archive)
        extracted = extract_members(archive, members, stage, prefixes=prefixes)
        raw_wrappers = manifest.get('wrappers')
        if isinstance(raw_wrappers, dict):
            for wrapper_dest, target_rel in raw_wrappers.items():
                if not isinstance(wrapper_dest, str) or not isinstance(target_rel, str):
                    raise ValueError(f'Invalid wrapper mapping in {asset}')
                if target_rel.startswith('/') or '..' in Path(target_rel).parts or '"' in target_rel or '$' in target_rel:
                    raise ValueError(f'Unsafe wrapper target in {asset}: {target_rel!r}')
                wrapper_path = stage / 'files' / wrapper_dest
                wrapper_path.parent.mkdir(parents=True, exist_ok=True)
                wrapper_path.write_text(f'#!/bin/sh\nexec "$HOME/{target_rel}" "$@"\n')
                wrapper_path.chmod(0o755)
                extracted[wrapper_dest] = wrapper_path
        verify = manifest.get('verify')
        if isinstance(verify, list) and len(verify) == 3 and all(isinstance(part, str) for part in verify):
            binary_rel, flag, expected = verify
            binary_path = extracted[binary_rel]
            actual = subprocess.check_output([str(binary_path), flag], text=True).strip()
            if actual != expected:
                raise ValueError(f'{asset} binary reported {actual!r}, expected {expected!r}')
        extras.update(extracted)
    return extras
