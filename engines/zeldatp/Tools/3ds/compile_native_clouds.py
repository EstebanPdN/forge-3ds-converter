#!/usr/bin/env python3
"""Prepare the shared sky layers once, checking each stage for variants."""
import argparse
import hashlib
import struct
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

from compile_native_assets import read_fst, stage_images
from j3d_native_textures import build_decoder, compact_texels, native_rows
from native_texture_pack import compile_images


def convert(iso):
    shared = None
    stages = 0
    with iso.open('rb') as disc:
        files = read_fst(disc)
        names = ['cloudtx_%02d' % i for i in range(1, 4)]
        for archive in sorted(files):
            if not archive.endswith('/STG_00.arc'):
                continue
            images = stage_images(disc, files, archive[:-10] + 'R00_00.arc')
            if not any(name in images for name in names):
                continue
            layers = [images.get(name) for name in names]
            if None in layers or (shared and shared != layers):
                raise ValueError('Different or incomplete cloud layers in ' + archive)
            shared = layers
            stages += 1
    if not shared:
        raise ValueError('Missing cloud layers')
    result = []
    with TemporaryDirectory() as root:
        folder = Path(root)
        decoder = folder / 'decoder'
        build_decoder(Path(__file__).resolve().parents[2], decoder)
        for i, data in enumerate(shared, 1):
            if data[:8] != bytes.fromhex('0302004000200000') or data[20:22]!=b'\x01\x01':
                raise ValueError('Unexpected sky sampler')
            raw, out = folder / f'{i}.bti', folder / f'{i}.img'
            raw.write_bytes(data)
            subprocess.run([decoder, raw, out], check=True)
            pixels = out.read_bytes()
            if struct.unpack_from('<6I', pixels) != (0x31474d49, 64, 32, 0, 1, 8192):
                raise ValueError('Unexpected sky image')
            fmt, tiled = compact_texels(pixels[24:])
            if fmt != 'la8':
                raise ValueError('Cloud intensity or alpha missing')
            result.append(dict(id=i, width=64, height=32, format=fmt,
                               levels=[native_rows(tiled, 64, 32, 2)]))
    return compile_images(result), stages


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--iso', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    bank, count = convert(args.iso)
    args.output.mkdir(parents=True, exist_ok=True)
    path = args.output / 'clouds.dnt'
    if not path.exists() or path.read_bytes() != bank:
        with path.open('xb') as f:
            f.write(bank)
    print(count, 'stages', len(bank), 'bytes', hashlib.sha256(bank).hexdigest())
