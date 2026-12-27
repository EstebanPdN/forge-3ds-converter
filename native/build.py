"""Compile the two v2.4 Twilight helpers. Run with TARGET and the source of
twilight-princess-3d at f69f57f4, tex3ds, libctru and LZ4. Use zig on PATH for
Linux/Windows or emsdk on PATH for web. The other six programs are unchanged."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os, sys, subprocess, tempfile

target, *args = sys.argv[1:]
source, tex, ctru, lz, out = map(lambda v: Path(v).resolve(), args)
sys.path.insert(0, str(source / 'Tools/converter'))
from twilight_tools import TARGETS
here = Path(__file__).resolve().parent
n = source/'Source/platforms/3ds'
host = source/'Tools/converter/host'
web, win, mac = target == 'web', target == 'windows-x64', target.startswith('mac-')
zig = os.getenv('ZIG', 'zig')
cc, cpp = (['emcc'], ['em++']) if web else (['clang'], ['clang++']) if mac else ([zig,'cc'], [zig,'c++'])
flags = ['-fwasm-exceptions'] if web else TARGETS[target] + ([] if mac else ['-fno-sanitize=all'])
inc = [f'-I{x}' for x in [here, n/'tests/native_engine_stubs', n, n/'runtime', source/'Tools/3ds', tex/'include', tex/'source', ctru/'include', lz/'lib']]
out.mkdir(parents=True, exist_ok=True)

def run(*cmd):
    subprocess.run(cmd, check=True)

def compile(job):
    file, role = job
    obj = tmp / (role + '-' + file.name + '.o')
    extra = ['-include', host/'windows.hpp'] if win else []
    if role == 'loader':
        extra += ['-include', here/'memory_file.hpp']
    opts = [*flags, '-O3', '-DNDEBUG', '-ffp-contract=off', '-fvisibility=hidden', *( ['-fPIC'] if target == 'linux-x64' else [] ), '-w', '-c', file, '-o', obj]
    if file.suffix == '.c':
        run(*cc, *opts)
    else:
        run(*cpp, *opts, '-std=c++20', *extra, *inc)
    return obj

def link(name, objs):
    iscore = name == 'forge_core'
    options = []
    if web:
        suffix = '.mjs'
        options = ['-O3', '-sALLOW_MEMORY_GROWTH', '-sSTACK_SIZE=4MB', '-sMODULARIZE', '-sEXPORT_ES6', '-sENVIRONMENT=worker', '-sINVOKE_RUN=0']
        if iscore:
            options += ['--no-entry','-sEXPORTED_FUNCTIONS=_forge_call,_malloc,_free','-sEXPORTED_RUNTIME_METHODS=HEAPU8']
        else:
            options += ['-sFORCE_FILESYSTEM','-sEXPORTED_FUNCTIONS=_main','-sEXPORTED_RUNTIME_METHODS=FS,callMain']
    else:
        suffix = ('.dll' if win else '.dylib' if mac else '.so') if iscore else '.exe' if win else ''
        if iscore: options += ['-dynamiclib' if mac else '-shared']
        if mac: options += ['-Wl,-dead_strip']
        if mac and iscore: options += ['-Wl,-install_name,@rpath/forge_core.dylib']
        else: options += ['-s']
        if win and not iscore:
            run(zig,'rc','/fo',tmp/'win.res','--',host/'windows.rc')
            options += [tmp/'win.res']
    path = out/(name + suffix)
    run(*cpp,*flags,*objs,*options,'-o',path)
    if win and iscore:
        (out/'c-lz4.c.lib').unlink(missing_ok=True)
    if mac:
        run('strip','-x',path)
        run('codesign','--force','--sign','-',path)

with tempfile.TemporaryDirectory() as folder:
    tmp = Path(folder)
    common = [(lz/'lib'/s,'c') for s in ('lz4.c','lz4hc.c')]
    if win: common += [(host/'windows.cpp','host')]
    loader = sorted((n/'native').glob('*.cpp')) + [n/'runtime'/s for s in ('texture_gx.cpp','gx_pica_material.cpp','resource_archive.cpp','data_file.cpp')]
    writer = [here/'writer.cpp', n/'runtime/data_file.cpp',n/'runtime/resource_archive.cpp',n/'native/game_source.cpp']
    with ThreadPoolExecutor(6) as pool:
        shared = list(pool.map(compile,common))
        link('data_twilight',shared + list(pool.map(compile,[(f,'writer') for f in writer])))
        link('forge_core',shared + list(pool.map(compile,[(here/'core.cpp','core')]+[(f,'loader') for f in [here/'cook.cpp',*loader]])))
