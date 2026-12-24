#!/usr/bin/env python3
"""The native image bank, native/images.dni (runs on the Mac, reads your own game data).

Builds the host converter (image_bank_build.cpp, which links the runtime's
disc and archive readers and the old GX texture decoder, so the stored texels
are the ones the console used to compute) and converts the disc's stand-alone
BTI and particle images of the formats the console does not pack itself
(CMPR, RGB565, C4, C8, C14X2). Layout: Source/platforms/3ds/native/
IMAGE_BANK_FORMAT.md.

  python3 -I Tools/3ds/native_image_bank.py --iso game.iso --output native/ [--report r.json]
"""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NATIVE = ROOT / 'Source/platforms/3ds'
OUTPUT_NAME = 'images.dni'
SOURCES = [HERE / 'image_bank_build.cpp', NATIVE / 'native/image_bank.cpp', NATIVE / 'native/image_pack.cpp',
           NATIVE / 'runtime/texture_gx.cpp', HERE / 'disc_image.cpp', NATIVE / 'runtime/resource_archive.cpp']
HEADERS = [HERE / 'image_bank_write.hpp', HERE / 'pretexture_walk.hpp', NATIVE / 'native/image_bank.hpp',
           NATIVE / 'native/image_pack.hpp', NATIVE / 'runtime/texture_gx.hpp', HERE / 'disc_image.hpp',
           NATIVE / 'runtime/resource_archive.hpp']


def converter(tools):
    """The converter binary; rebuilt only when a source changed."""
    tools.mkdir(parents=True, exist_ok=True)
    target = tools / 'image_bank_build'
    receipt = target.with_suffix('.build.json')
    h = hashlib.sha256()
    for p in SOURCES + HEADERS:
        h.update(str(p).encode())
        h.update(p.read_bytes())
    key = h.hexdigest()
    prior = json.loads(receipt.read_text()) if receipt.exists() else {}
    if not (target.exists() and prior.get('inputs') == key):
        command = ['clang++', '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror', *map(str, SOURCES), '-o', str(target)]
        subprocess.run(command, check=True)
        receipt.write_text(json.dumps({'inputs': key, 'command': command}, indent=1) + '\n')
    return target


def build(iso, output_dir, tools=None):
    """Writes output_dir/images.dni; returns the converter's report."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        binary = converter(Path(tools) if tools else Path(tmp) / 'tools')
        target = output_dir / OUTPUT_NAME
        if target.exists():
            target.unlink()
        report_path = Path(tmp) / 'report.json'
        subprocess.run([str(binary), '--disc', str(iso), '--output', str(target), '--report', str(report_path)], check=True)
        report = json.loads(report_path.read_text())
    report['sha256'] = hashlib.sha256(target.read_bytes()).hexdigest()
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('--iso', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True, help='native asset folder (images.dni is written there)')
    parser.add_argument('--report', type=Path)
    args = parser.parse_args()
    report = build(args.iso, args.output)
    if args.report:
        args.report.write_text(json.dumps(report, indent=1) + '\n')
    print(json.dumps({k: report[k] for k in ('keys', 'chunks', 'bytes', 'sha256')}))
    return 0


if __name__ == '__main__':
    sys.exit(main())
