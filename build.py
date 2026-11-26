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
BASE = 'https://github.com/EstebanPdN/forge-3ds-converter/releases/download/v1.2.0/'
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
        for name in ('twilight_pack.py', 'worms_pack.py', 'cartridge.py', 'gamecube.py'):
            shutil.copy2(SOURCE / name, backend)
        decoder = backend / ('nodtool.exe' if platform == 'win32' else 'nodtool')
        shutil.copy2(helper, decoder)
        decoder.chmod(0o755)
        shutil.copytree(SOURCE / 'third_party/nodtool', backend / 'nodtool-licenses')
        ui = work / 'app'
        run(SOURCE / 'node_modules/.bin/asar', 'extract', backend.parent / 'app.asar', ui)
        shutil.copytree(SOURCE / 'ui', ui / 'ui', dirs_exist_ok=True)
        for entry in ('package.json', 'main.cjs', 'preload.cjs', 'ports.json'):
            shutil.copy2(SOURCE / entry, ui)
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
            subprocess.run(['tar','czf',package,product.name], cwd=product.parent, check=True)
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
    for target in args.target or TARGETS:
        if target not in TARGETS:
            parser.error(f'Unknown target: {target}')
        build(target)
