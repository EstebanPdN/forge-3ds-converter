"""Build the DuskLight model level-of-detail tools as WebAssembly (WASI preview 1).

One binary runs on every desktop target through Node's WASI, inside the
Electron app. It must write the same zelda.lod, byte for byte, as the
developer's native build on Apple silicon (DuskLight Tools/3ds/model_lod.py),
so two platform details of that build are reproduced:

- Fused multiply-add. Clang contracts a * b + c inside one expression
  (-ffp-contract=on) and Apple silicon executes it as one rounding. WebAssembly
  has no fused instruction, so the unoptimized IR's llvm.fmuladd calls become
  llvm.fma before optimization; the WASI libc fma is exact.
- cos and sin of the joint angles. apple_sincos.c supplies Apple's libm values
  (apple_arm64_sincos.bin, made by make_apple_sincos.cpp).

Needs Homebrew llvm, lld, wasi-libc and wasi-runtimes. The result is pinned in
pins.json: a different toolchain that changes the output stops the build until
the new binary is proven against the reference again.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent
TREE = HERE / 'dusklight'
AURORA = TREE / 'Source/extern/aurora'
RUNTIME = TREE / 'Source/platforms/3ds/runtime'
BUILDER = [TREE / 'Tools/3ds/model_lod_build.cpp', RUNTIME / 'disc.cpp', RUNTIME / 'resource_archive.cpp',
           RUNTIME / 'model_lod_store.cpp', AURORA / 'lib/gx/dl.cpp', AURORA / 'lib/gx/attr_fmt.cpp']
CHECKER = [HERE / 'store_check.cpp', RUNTIME / 'model_lod_store.cpp']
# The flags of the developer build (model_lod.py), for WASI without exceptions.
FLAGS = ['--target=wasm32-wasip1', '-std=c++20', '-O2', '-Wall', '-Wextra', '-DTARGET_PC=1', '-DDUSK_TARGET_3DS=1',
         '-I' + str(AURORA / 'include'), '-Wno-switch', '-fno-exceptions', '-ffp-contract=on',
         '-ffile-prefix-map=' + str(HERE) + '=model_lod']
LINK = ['--target=wasm32-wasip1', '-fno-exceptions', '-Wl,-z,stack-size=8388608', '-Wl,--strip-debug']
PINS = json.loads((HERE / 'pins.json').read_text())


def clang():
    for candidate in (os.environ.get('WASI_CLANG'), '/opt/homebrew/opt/llvm/bin/clang', '/usr/local/opt/llvm/bin/clang'):
        if candidate and Path(candidate).is_file():
            return Path(candidate)
    raise SystemExit('Install Homebrew llvm, lld, wasi-libc and wasi-runtimes (or set WASI_CLANG).')


def sha256(path):
    with open(path, 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def run(*args):
    subprocess.run([str(a) for a in args], check=True)


def fused(cc, source, work):
    """Compiles one C++ file with every contracted a * b + c as an exact fma."""
    ir = work / (source.stem + '.ll')
    run(cc.with_name('clang++'), *FLAGS, '-Xclang', '-disable-llvm-passes', '-S', '-emit-llvm', source, '-o', ir)
    text = ir.read_text()
    ir.write_text(re.sub(r'@llvm\.fmuladd\.', '@llvm.fma.', text))
    obj = work / (source.stem + '.o')
    run(cc.with_name('clang++'), '--target=wasm32-wasip1', '-O2', '-c', ir, '-o', obj)
    return obj


def build(out, pinned=True):
    """Writes model_lod_build.wasm and model_lod_check.wasm to out; returns their paths."""
    cc = clang()
    table = HERE / 'apple_arm64_sincos.bin'
    if sha256(table) != PINS['apple_arm64_sincos.bin']:
        raise SystemExit('apple_arm64_sincos.bin does not match pins.json')
    out.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        objects = [fused(cc, source, work) for source in BUILDER]
        shim = work / 'apple_sincos.o'
        run(cc, '--target=wasm32-wasip1', '-std=c23', '-O2', '-Wall', '-Wextra',
            '-ffile-prefix-map=' + str(HERE) + '=model_lod', '-c', HERE / 'apple_sincos.c', '-o', shim)
        builder = work / 'model_lod_build.wasm'
        run(cc.with_name('clang++'), *LINK, *objects, shim, '-Wl,--wrap=cos', '-Wl,--wrap=sin', '-o', builder)
        checker = work / 'model_lod_check.wasm'
        run(cc.with_name('clang++'), *FLAGS, *LINK, *CHECKER, '-o', checker)
        for path in (builder, checker):
            if pinned and sha256(path) != PINS[path.name]:
                raise SystemExit(f'{path.name} is {sha256(path)}, pins.json expects {PINS[path.name]}. '
                                 'The toolchain changed the binary: prove that the new builder writes the reference '
                                 'zelda.lod byte for byte (README, "Model detail levels") before updating pins.json.')
            shutil.copy2(path, out / path.name)
    return out / 'model_lod_build.wasm', out / 'model_lod_check.wasm'


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--out', type=Path, default=HERE.parent / 'Build/model-lod')
    parser.add_argument('--unpinned', action='store_true', help='skip the pins.json check (to prove a new toolchain)')
    args = parser.parse_args()
    for path in build(args.out, pinned=not args.unpinned):
        print(sha256(path), path.name)
