"""Build portable desktop packages from macOS with Node, npm ci and Python 3.12+."""
import argparse
import json
import hashlib
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile

SOURCE = Path(__file__).resolve().parent
OUT = SOURCE / 'Build'
CACHE = OUT / 'cache'
BASE = 'https://github.com/EstebanPdN/forge-3ds-converter/releases/download/v1.2/'
NOD = 'https://github.com/encounter/nod/releases/download/v1.4.4/'
TARGETS = json.loads((SOURCE / 'dependencies.json').read_text())
NAME = 'Forge 3DS Converter'


def run(*args):
    subprocess.run(args, check=True)


def icon(folder, platform):
    art = SOURCE / 'ui/art/forge.png'
    if platform == 'darwin':
        icons = folder / 'dusk.iconset'
        icons.mkdir()
        for size in (16, 32, 128, 256, 512):
            for scale in (1, 2):
                suffix = '@2x' if scale == 2 else ''
                run('sips', '-Z', str(size * scale), art, '--out', icons / f'icon_{size}x{size}{suffix}.png')
        run('iconutil', '-c', 'icns', icons)
        return [f'--icon={folder}/dusk.icns']
    if platform == 'win32':
        data = (SOURCE / 'ui/icon.png').read_bytes()
        (folder / 'dusk.ico').write_bytes(struct.pack('<HHHBBBBHHII', 0,1,1,0,0,0,0,1,32,len(data),22) + data)
        return [f'--icon={folder}/dusk.ico']
    return []


def dependency(filename, checksum):
    path = CACHE / filename
    if not path.exists():
        with tempfile.NamedTemporaryFile(dir=CACHE, delete_on_close=False) as download:
            download.close()
            url = (NOD if filename.startswith('nodtool') else BASE) + filename
            run('curl', '-fLsS', '--retry', '3', url, '-o', download.name)
            with open(download.name, 'rb') as stream:
                if hashlib.file_digest(stream, 'sha256').hexdigest() != checksum:
                    raise ValueError(f'Invalid download: {filename}')
            shutil.copyfile(download.name, path)
    with path.open('rb') as stream:
        if hashlib.file_digest(stream, 'sha256').hexdigest() != checksum:
            raise ValueError(f'Invalid cached file: {filename}')
    return path


def build(target):
    CACHE.mkdir(parents=True, exist_ok=True)
    platform = {'mac': 'darwin', 'windows': 'win32', 'linux': 'linux'}[target.split('-')[0]]
    arch = 'arm64' if target == 'mac-arm64' else 'x64'
    archive, helper = [dependency(name, sha) for name, sha in TARGETS[target].items()]
    with tempfile.TemporaryDirectory(dir=OUT) as temp:
        work = Path(temp)
        base = work / 'base'
        base.mkdir()
        run('tar', '-xf', archive, '-C', base)
        backend, = base.rglob('resources/backend') if platform != 'darwin' else base.rglob('Resources/backend')
        for name in ('disc_tools.py', 'worms_pack.py', 'cartridge.py', 'prepare.py', 'gamecube.py', 'twilight_save.py'):
            shutil.copy2(SOURCE / name, backend)
        # Super Mario 64 DS: the data.sm64ds packer and native bank cook, vendored from the
        # SM64DS repository (tools/sm64ds_packer/bundle.py). Replaces the base package's copy.
        shutil.rmtree(backend / 'sm64ds')
        shutil.copytree(SOURCE / 'engines/sm64ds', backend / 'sm64ds')
        ports = json.loads((SOURCE / 'ports.json').read_text())
        # Twilight Princess 3D: the game's own converter, with its programs for this system.
        engine = SOURCE / 'engines/zeldatp'
        shutil.copytree(engine, backend / 'zeldatp', ignore=shutil.ignore_patterns('programs', '__pycache__'))
        shutil.copytree(engine / 'programs' / target, backend / 'zeldatp/programs')
        waker = 'wwconvert.exe' if platform == 'win32' else 'wwconvert'
        shutil.copy2(SOURCE / 'engines/windwaker' / target / waker, backend / waker)
        (backend / 'twilight_pack.py').unlink(missing_ok=True)  # the DuskLight betas' packer, up to 1.6
        decoder = backend / ('nodtool.exe' if platform == 'win32' else 'nodtool')
        shutil.copy2(helper, decoder)
        decoder.chmod(0o755)
        shutil.copytree(SOURCE / 'third_party/nodtool', backend / 'nodtool-licenses')
        ui = work / 'app'
        run(SOURCE / 'node_modules/.bin/asar', 'extract', backend.parent / 'app.asar', ui)
        shutil.copytree(SOURCE / 'ui', ui / 'ui', dirs_exist_ok=True, ignore=shutil.ignore_patterns('.DS_Store', 'minish*.webp'))
        for old in (ui / 'ui/logo.png', *(ui / 'ui/art').glob('dusklight*'), *(ui / 'ui/art').glob('minish*.webp')):
            old.unlink(missing_ok=True)
        for entry in ('package.json', 'main.cjs', 'preload.cjs', 'updater.cjs'):
            shutil.copy2(SOURCE / entry, ui)
        shutil.copy2(SOURCE / 'ports.json', ui)
        for key, port in ports.items():
            for picture in (port['logo'], port['art'], 'art/' + key + '.webp'):
                if not (ui / 'ui' / picture).is_file():
                    raise FileNotFoundError(f'ui/{picture} is missing. Put it there; it is not in the repository.')
        run(SOURCE / 'node_modules/.bin/electron-packager', ui, NAME, '--electron-version=44.9.3',
            f'--platform={platform}', f'--arch={arch}', f'--out={work}', '--no-prune',
            '--app-bundle-id=org.estebansforge.romconverter', *icon(work, platform))
        product = work / f'{NAME}-{platform}-{arch}'
        if platform == 'darwin':
            product = product / f'{NAME}.app'
            shutil.copytree(backend, product / 'Contents/Resources/backend', symlinks=True)
            run('codesign', '--force', '--deep', '--sign', '-', product)
            run('codesign', '--verify', '--deep', '--strict', product)
        else:
            shutil.copytree(backend, product / 'resources/backend', symlinks=True)
        extension = '.tar.gz' if platform == 'linux' else '.zip'
        package = work / ('Forge-3DS-Converter-' + target + extension)
        if platform == 'linux':
            subprocess.run(['tar','--no-xattrs','--no-mac-metadata','-czf',package,product.name], cwd=product.parent, check=True)
        else:
            run('ditto', '-c', '-k', '--keepParent', '--norsrc', product, package)
        package.replace(OUT / package.name)
        if target == 'mac-arm64':
            dest = OUT / product.name
            if dest.exists():
                shutil.rmtree(dest)
            shutil.move(product, dest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('target', nargs='*', help=' '.join(TARGETS))
    args = parser.parse_args()
    for target in args.target:
        if target not in TARGETS:
            parser.error(f'Unknown target: {target}')
    for target in args.target or TARGETS:
        build(target)
    archives = [OUT / ('Forge-3DS-Converter-' + t + ('.tar.gz' if t.startswith('linux') else '.zip')) for t in TARGETS]
    if all(path.exists() for path in archives):
        lines = []
        for path in sorted(archives):
            with path.open('rb') as stream:
                lines.append(f'{hashlib.file_digest(stream, "sha256").hexdigest()}  {path.name}\n')
        (OUT / 'Converter-SHA256SUMS.txt').write_text(''.join(lines))
