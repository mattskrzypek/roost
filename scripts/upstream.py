"""Verify pinned archives and stage only their named members."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import tarfile

from common import digest, run


def check_download(url: str, checksum: str, archive: Path) -> None:
    if not url.startswith('https://github.com/') or not re.fullmatch(r'[a-f0-9]{64}', checksum):
        raise ValueError(f'Invalid pinned release metadata for {url}')
    run(['curl', '--fail', '--show-error', '--silent', '--location', '--retry', '3', '--output', str(archive), url])
    if digest(archive) != checksum:
        raise ValueError(f'Upstream release SHA-256 mismatch for {url}')


def extract_members(archive: Path, members: dict[str, str], directory: Path) -> dict[str, Path]:
    result: dict[str, Path] = {}
    with tarfile.open(archive, 'r:*') as bundle:
        for name, destination in members.items():
            member = bundle.getmember(name)
            if not member.isfile():
                raise ValueError(f'Expected a regular file inside {archive.name}: {name}')
            source = bundle.extractfile(member)
            if source is None:
                raise ValueError(f'Cannot read {archive.name} member {name}')
            staged = directory / Path(name).name
            with source, staged.open('xb') as output:
                shutil.copyfileobj(source, output)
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


def download_extras(root: Path, directory: Path, assets: list[str]) -> dict[str, Path]:
    metadata = json.loads((root / 'manifests/upstream.json').read_text())
    font_files = [f'JetBrainsMonoNerdFont{family}-{style}.ttf'
                  for family in ('', 'Mono') for style in ('Regular', 'Bold', 'Italic', 'BoldItalic')]
    recipes = {
        'starship': {'starship': '.local/bin/starship'},
        'nerd-font': {name: f'.local/share/fonts/izzet-pigeons/{name}' for name in [*font_files, 'OFL.txt']},
    }
    extras: dict[str, Path] = {}
    for asset in sorted(set(assets) - {'fresh'}):
        manifest = metadata[asset]
        stage = directory / asset
        stage.mkdir()
        archive = stage / 'release.tar'
        check_download(manifest['url'], manifest['sha256'], archive)
        extras.update(extract_members(archive, recipes[asset], stage))
    return extras
