"""The steps of data_twilight.py. Each runs in a process that notes what it reads.

A step returns its result and the files it wrote; serve() adds the files it read.
Anything that changes what a step makes must be one of its arguments or a file:
the receipts know nothing else (data_twilight.py).
"""
import functools
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import sysconfig
import tempfile
import threading
import time
import traceback
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
NATIVE = ROOT / 'Source/platforms/3ds'
sys.path.insert(0, str(HERE))

WORK = ISO = JOBS = SEEN = ARCHIVES = TOOLS = None
ROOM = 128  # MiB that the writer of data.twilight may hold of it
COUNTS = {}  # by path, whether reads() names it
# The converter's own programs. A folder of ready ones (Tools/converter/twilight_tools.py)
# takes the place of the compiler on a computer that has none.
MODEL_PROGRAMS = 'decode', 'inspect', 'etc-encoder', 'mesh_levels', 'cook_models'
READY = *MODEL_PROGRAMS, 'image_bank_build', 'data_twilight'
# With that folder comes the library (forge_core.py) and here lie the lists of fewer
# triangles that are known already, which it needs to finish a model by itself.
KNOWN = HERE / 'known_levels.zlib'
WINDOWS = os.name == 'nt'


def program(folder, name):
    return Path(folder) / (name + '.exe' * WINDOWS)


def tool(name):
    """One of the converter's programs where it is run from: ready ones stay where they are."""
    return program(TOOLS or WORK / 'tools', name)


def end_with_this_process():
    """What the caller runs in case the run stops it or is gone itself: this
    process and the programs it has started end together."""
    if WINDOWS:
        # They are in a job, which ends them when the last handle to it closes: the one of this process.
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateJobObjectW.restype = kernel.GetCurrentProcess.restype = wintypes.HANDLE
        kernel.CreateJobObjectW.argtypes = wintypes.LPVOID, wintypes.LPCWSTR
        kernel.SetInformationJobObject.argtypes = wintypes.HANDLE, ctypes.c_int, wintypes.LPVOID, wintypes.DWORD
        kernel.AssignProcessToJobObject.argtypes = wintypes.HANDLE, wintypes.HANDLE
        limits = (ctypes.c_byte * 144)()  # JOBOBJECT_EXTENDED_LIMIT_INFORMATION of 64-bit Windows
        ctypes.c_uint32.from_buffer(limits, 16).value = 0x2000  # LimitFlags: JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        job = kernel.CreateJobObjectW(None, None)
        if not (job and kernel.SetInformationJobObject(job, 9, limits, len(limits)) and
                kernel.AssignProcessToJobObject(job, kernel.GetCurrentProcess())):
            raise ctypes.WinError(ctypes.get_last_error())
        return lambda *_: os._exit(1)
    os.setpgid(0, 0)
    end = lambda *_: os.killpg(0, signal.SIGKILL)
    signal.signal(signal.SIGTERM, end)
    return end


def patient(do, *arguments):
    """do(*arguments). On Windows nobody opens, renames or removes a file while another
    process, or a virus scanner, has it for itself, which is a moment: it is tried again."""
    for wait in (.01, .1, .2, .5, 1, 2, 5) if WINDOWS else ():
        try:
            return do(*arguments)
        except PermissionError:
            time.sleep(wait)
    return do(*arguments)


def replace(fresh, path):
    patient(os.replace, fresh, path)


def shared(path, data):
    """Writes a file, whole or not at all, that another process may write at the same
    time, with the same in it: the first one stays."""
    fresh = path.with_name(f'{path.name}.{os.getpid()}.part')
    fresh.write_bytes(data)
    try:
        # Neither takes the place of a file. A link leaves for a moment two names of one
        # file, and on Windows the other process could not read it while one is removed.
        patient(os.rename if WINDOWS else os.link, fresh, path)
    except FileExistsError:
        if patient(path.read_bytes) != data:
            raise RuntimeError(f'Different existing bank at {path}')
    finally:
        patient(lambda: fresh.unlink(missing_ok=True))


def empty(folder):
    """An empty folder, whatever was in it. On Windows what is removed may stay for a moment."""
    for wait in (.1, .2, .5, 1, 2, 5) if WINDOWS else ():
        shutil.rmtree(folder, ignore_errors=True)
        try:
            return folder.mkdir()
        except OSError:
            time.sleep(wait)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir()


def sum_of(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def start(work, iso, jobs, tools=None, room=ROOM):
    """Prepares a process for steps. From here on it notes every file it reads
    or looks for, every folder it lists and every program and file it hands to
    another program; the compiler adds the headers."""
    # It takes its programs along when the run stops it or is gone itself: those
    # of a run that was killed went on writing in the folder of the next one.
    end = end_with_this_process()
    threading.Thread(target=lambda: (multiprocessing.parent_process().join(), end()), daemon=True).start()
    global WORK, ISO, JOBS, SEEN, TOOLS, ROOM
    WORK, ISO, JOBS, SEEN, TOOLS, ROOM = Path(work), Path(iso), jobs, set(), tools and Path(tools), room
    tempfile.tempdir = str(WORK / 'tmp')
    if WINDOWS:  # what cannot be removed yet goes with the folder at the end
        tempfile.TemporaryDirectory = functools.partial(tempfile.TemporaryDirectory, ignore_cleanup_errors=True)
    os.environ['CC_PRINT_HEADERS'] = '1'
    os.environ['CC_PRINT_HEADERS_FILE'] = str(headers())

    def note(event, args):
        if event == 'open':
            found = [args[0]] if not isinstance(args[0], int) and args[2] & (os.O_RDWR | os.O_WRONLY) == os.O_RDONLY else []
        elif event in ('os.listdir', 'os.scandir'):
            found = [] if isinstance(args[0], int) else [args[0] or '.']
        elif event == 'subprocess.Popen':
            # Windows tells the command as one line, in which only names with a space have quotes.
            line = [a or b for a, b in re.findall(r'"([^"]*)"|(\S+)', args[1])] if isinstance(args[1], str) else args[1]
            found = [a for a in (args[0], *line) if a and os.path.isfile(a)]
        else:
            return
        SEEN.update(os.path.abspath(os.fsdecode(path)) for path in found)
    sys.addaudithook(note)
    if TOOLS:
        library()
        # these two are compiled where they are used
        import j3d_native_textures
        import native_image_bank
        # Run without the .exe of its name, which Windows adds.
        j3d_native_textures.build_decoder = lambda _, output: shutil.copy2(program(TOOLS, 'decode'), program(output.parent, output.name))
        native_image_bank.converter = lambda _: program(TOOLS, 'image_bank_build')


def library():
    """The converter's library, with what it knows, if it runs here: some computers
    stop a program that they have not seen. Without it the programs do its work."""
    import forge_core
    try:
        forge_core.load(TOOLS)
    except OSError as error:
        print(f'Without the library: {error}', file=sys.stderr, flush=True)
    if forge_core.ready() and KNOWN.is_file():
        forge_core.known(zlib.decompress(KNOWN.read_bytes()))


def headers():
    return WORK / 'tmp' / f'headers-{os.getpid()}'


def reads(wrote):
    """What this process has read so far, but for what has a sum of its own in the
    receipt (the disc, the banks behind the links in bare and packs), its own
    output and its temporary files."""
    if headers().exists():
        SEEN.update(os.path.abspath(line) for line in headers().read_text().splitlines())
    paths = set(SEEN)
    # A module may come from its .pyc; what counts is its source. The runner
    # is not one of them: it decides when a step runs, not what it makes.
    for name, module in list(sys.modules.items()):
        source = getattr(module, '__file__', None)
        if source and name not in ('__main__', '__mp_main__'):
            paths.add(os.path.abspath(source))
        if '.' not in name and (not source or Path(source).parent != HERE):
            paths.add(str(HERE / (name + '.py')))  # not there; if it were, it would be the one imported
    # Python lists the folders it imports from: the modules themselves count.
    folders = {os.path.abspath(p) for p in sys.path}
    library = sysconfig.get_path('stdlib') + os.sep
    own = {str(ISO), *map(str, wrote)}
    beside = tuple(str(WORK / name) + os.sep for name in ('tmp', 'bare', 'packs', 'ready'))
    paths = [p for p in paths if p not in own and p not in folders and not p.startswith(beside)]
    for p in paths:
        if p not in COUNTS:
            COUNTS[p] = not p.endswith('.pyc') and not (os.path.isdir(p) and p.startswith(library)) and \
                (os.path.isfile(p) or os.path.isdir(p) or not os.path.exists(p))
    return sorted(p for p in paths if COUNTS[p])


class RejectedBank(RuntimeError):
    """The key and diagnostic travel back to the parent process for one rebuild."""


class Part(float):
    """How far a step is, 0 to 1: what comes through the pipe before its result."""


tell = lambda part: None  # Part


def serve(pipe, *common):
    """A process for steps: does those that come through the pipe until it closes."""
    global tell
    tell = pipe.send
    start(*common)
    while True:
        try:
            step, *arguments = pipe.recv()
        except EOFError:
            return
        try:
            result, wrote = globals()[step](*arguments)
            done = None, (result, reads(wrote), [str(p) for p in wrote])
        except RejectedBank as error:
            traceback.print_exc()
            done = error, None
        except BaseException as error:
            traceback.print_exc()
            done = f'{type(error).__name__}: {error}', None
        pipe.send(done)


def whole(path, data):
    """Writes a file under another name first: an interrupted run leaves none."""
    fresh = path.with_name(path.name + '.part')
    fresh.write_bytes(data)
    replace(fresh, path)
    return path


def bank(name, data):
    (WORK / 'small').mkdir(exist_ok=True)
    return whole(WORK / 'small' / name, data)


def programs(made):
    """Programs go to their place whole, under a new inode: macOS stops one
    whose file was written over."""
    for path in made:
        replace(path, WORK / 'tools' / path.name)
    return None, [WORK / 'tools' / path.name for path in made]


def converters(codec):
    """The programs that decode, encode and check a model's bank, make its lists
    of fewer triangles and make the ready model. The same sources give the same
    bytes, so a bank stays when they were compiled again for nothing."""
    from compile_native_assets import build_encoder, tools
    from cook_models import cooker
    from native_mesh_levels import build
    with tempfile.TemporaryDirectory() as folder:
        encoder, reducer = Path(folder) / 'etc-encoder', Path(folder) / 'mesh_levels'
        build_encoder(ROOT, Path(codec), encoder)
        build(reducer)
        return programs([*tools(Path(folder)), encoder, reducer, cooker(folder)])


def writer(lz4):
    """data_twilight.cpp."""
    sources = [HERE / 'data_twilight.cpp', *(NATIVE / name for name in ('runtime/data_file.cpp', 'runtime/resource_archive.cpp', 'native/game_source.cpp'))]
    with tempfile.TemporaryDirectory() as folder:
        target = Path(folder) / 'data_twilight'
        subprocess.run(['clang++', '-std=c++20', '-O2', '-Wall', '-Wextra', '-Werror', '-I' + str(NATIVE), '-I' + str(Path(lz4) / 'include'),
                        *map(str, sources), str(Path(lz4) / 'lib/liblz4.a'), '-Wl,-w', '-o', str(target)], check=True)
        return programs([target])


def pack_of(work, key):
    """A ready model on its way to data.twilight, both parts of it."""
    return work / 'ready' / (key + '.pack')


def pack(key):
    return pack_of(WORK, key)


def keep(key, original, bank):
    """Where a bank goes, and what its report row says of it. The library knows which lists of
    fewer triangles the models of the game get: then the ready model stays, packed as
    data.twilight has it. If not, the bank, for the steps that look for them."""
    import forge_core
    answer, why, packed = forge_core.ready_model(key, original, bank) or (forge_core.UNKNOWN, None, None)
    if answer == forge_core.UNKNOWN:
        shared(WORK / 'banks' / (key + '.dna'), bank)
        return {}
    if why:
        return dict(finished=True, refused=why)
    shared(pack(key), packed)
    return dict(finished=True)


def archives():
    """The converter of models; it remembers what this process has converted."""
    global ARCHIVES
    if not ARCHIVES:
        import forge_core
        from compile_native_assets import Archives
        whole = forge_core.ready()
        ARCHIVES = Archives(open(ISO, 'rb'), tool('decode'), None, keep if whole else WORK / 'banks', etc=tool('etc-encoder'), compact=True,
                            there=(lambda key: pack(key).is_file()) if whole else (lambda key: False))
    return ARCHIVES


def forms(rows):
    """The rows with a bank: a model's own, or those of each that lends it images."""
    return [form for row in rows for form in (row, *row.get('variants', ())) if form.get('bank_key')]


def short(form):
    """What the rest of the run needs of a finished model's row. How it was made is only
    known to the first who does."""
    if not form.get('finished'):
        return form
    out = {name: form[name] for name in ('archive', 'model', 'provider', 'status', 'source_sha256', 'bank_key', 'bytes', 'finished', 'refused') if form.get(name)}
    if form.get('stage_dependencies'):
        out['stage_dependencies'] = [dict(slot=one['slot']) for one in form['stage_dependencies']]
    if 'variants' in form:
        out['variants'] = [short(one) for one in form['variants']]
    return out


def archive(name):
    """The banks of one archive's models, or the ready models; its report rows."""
    rows = [short(row) for row in archives().rows(name)]
    made = {pack(form['bank_key']) if form.get('finished') else WORK / 'banks' / (form['bank_key'] + '.dna') for form in forms(rows) if not form.get('refused')}
    return rows, sorted(made)


def inspect(rows):
    """The banks of some archives, {archive: its report rows}, through the game's
    own reader. A step of its own: every change of the renderer changes that
    program, and none changes a bank."""
    for name, made in rows.items():
        archives().inspect(tool('inspect'), WORK / 'banks', name, made)
    return None, []


def levels(name, banks):
    """Of the banks that lie in `bare`, those of one archive's models, by key: what
    native_mesh_levels.owners() has of it, and its sum. A bank again, with the lists
    of fewer triangles for when the model is small, if one pays; a row for each."""
    import native_mesh_levels as maker
    with open(ISO, 'rb') as disc, tempfile.TemporaryDirectory() as folder:
        lines, rows = maker.ask(disc, maker.read_fst(disc), name, {key: one for key, (*one, _) in banks.items()}, folder)
        if lines:
            rows |= maker.run(tool('mesh_levels'), WORK / 'bare', lines)
    made = []
    for key, (*_, total) in banks.items():
        bare = patient((WORK / 'bare' / (key + '.dna')).read_bytes)
        # It may be another folder's, where somebody else is at work.
        if hashlib.sha256(bare).hexdigest() != total:
            raise RuntimeError('a bank changed while its lists were made; run it again')
        if section := maker.compile_map(rows[key].pop('meshes', ())):
            rows[key]['bytes'] = len(section)
            made.append(whole(WORK / 'levels' / (key + '.dna'), maker.with_levels(bare, section)))
    return rows, made


def looks():
    import native_blo_looks
    data, report = native_blo_looks.build(ISO)
    return dict(refused=len(report['refused'])), [bank('looks.dnl', data)] if data else []


def images():
    import native_image_bank
    report = native_image_bank.build(ISO, WORK / 'small')
    return dict(keys=report['keys']), [WORK / 'small/images.dni']


def clouds():
    import compile_native_clouds
    data, stages = compile_native_clouds.convert(ISO)
    return dict(stages=stages), [bank('clouds.dnt', data)]


def grass():
    import compile_native_foliage
    mesh, textures, _ = compile_native_foliage.convert(ISO)
    return None, [bank('grass.dnp', mesh), bank('grass.dnt', textures)]


def models(report, banks):
    """The ready models of the banks in `packs`, which `report` lists; `banks` is their sum."""
    from cook_models import cook
    output, packs = WORK / 'models', WORK / 'packs'
    empty(output)
    result = cook(packs, ISO, [report], output, JOBS, tool('cook_models'))
    # The banks may be another folder's, where somebody else is at work.
    if sum_of({path.stem: hashlib.sha256(path.read_bytes()).hexdigest() for path in packs.iterdir()}) != banks:
        raise RuntimeError('a bank changed while the ready models were made; run it again')
    parts = [output / f'{key}.{part}' for key in result['models'] for part in ('cpu', 'gpu')]
    return dict(version=result['version'], refused=result['refused'], bytes={key: m['bytes'] for key, m in result['models'].items()}), parts


def unfinished(output, work):
    """Where the file is until it is checked. Each work folder, which one run uses at
    a time, has its own: with one name for all, two runs wrote over each other and
    half a file got the output's name."""
    return Path(f'{output}.{sum_of(str(work))[:8]}.part')


def run_writer(mode, *arguments, share=None):
    """data_twilight, from the folder of its file, for the game's reader takes a short name
    only. share: (from, to) of the step, which its lines of progress go over. Its last line."""
    path, *rest = arguments
    line = ''
    with tempfile.TemporaryFile('w+') as wrong:
        with subprocess.Popen([str(tool('data_twilight')), mode, *rest], cwd=path, stdout=subprocess.PIPE, stderr=wrong, text=True) as writer:
            for line in writer.stdout:
                if line.startswith('progress '):
                    if share:
                        tell(Part(share[0] + (share[1] - share[0]) * int(line[9:]) / 100))
                else:
                    print(line, end='', flush=True)
        wrong.seek(0)
        if writer.returncode:
            raise RuntimeError(wrong.read().strip() or f'the writer stopped ({writer.returncode})')
    return line


def file(plan, output, parts, known):
    """data.twilight, checked before it takes its name; `parts` is the sum of what goes in.
    known: of the file that this disc gives, the sum of the part that names every block of
    it by its own. If this is that one, to read it again is enough; if not, all of it is
    compared with the disc."""
    fresh = unfinished(output, WORK)
    fresh.unlink(missing_ok=True)
    try:
        folder, name = fresh.parent, fresh.name
        run_writer('build', folder, plan, name, str(JOBS), str(ROOM), share=(0, .9))
        done = run_writer('verify', folder, name, share=(.9, 1)).split()
        if known and done[1] == known:
            print('Every byte is the one that this disc gives', flush=True)
        else:
            run_writer('check', folder, plan, name, str(JOBS))
        # On the disk before it has its name, or a power cut leaves half of it there.
        with fresh.open('r+b') as written:
            try:
                import fcntl
                fcntl.fcntl(written, fcntl.F_FULLFSYNC)
            except (ImportError, AttributeError, OSError):  # only macOS has it, and not for every kind of volume
                os.fsync(written.fileno())
        replace(fresh, output)
    finally:
        fresh.unlink(missing_ok=True)
    return None, [Path(output)]
