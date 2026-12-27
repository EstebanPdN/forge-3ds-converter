#!/usr/bin/env python3
"""Makes data.twilight, the one file the game reads from the SD card, from the
player's own disc image (private data; runtime/DATA_FILE_FORMAT.md).

  python3 -I Tools/3ds/data_twilight.py --iso game.iso --output data.twilight [--work DIR] [--jobs N]

Everything made on the way stays in the work folder, and a later run makes
again only what changed. Each step runs in a process that notes every file it
reads (data_twilight_steps.py): the converter's modules, its programs and their
sources and headers, the folders it lists, the files it looks for in vain. Its
receipt keeps the SHA-256 of each, the step's arguments, the sum of the disc,
the versions of Python and the compiler, and the SHA-256 of what it wrote. A
step is up to date when every one of them is still the same; no date is
trusted, and there is no list of sources to forget one in.

--banks takes the models' banks of a finished conversion (its folder and its
reports) in place of converting them here. Archives that its reports do not
name are converted as always, and so are the five small banks.
"""
import argparse
import contextlib
import hashlib
import json
import multiprocessing
import multiprocessing.connection
import os
import re
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import time
import zlib

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import data_twilight_steps as steps
import forge_limits
from data_twilight_steps import sum_of
from list_stage_spawns import read_fst


def stop(why):
    raise SystemExit('data_twilight.py: ' + why)


# What a disc image is packed in when it is no plain one, by its first bytes.
PACKED = {b'RVZ\1': 'an RVZ', b'WIA\1': 'a WIA', b'\1\xc0\x0b\xb1': 'a GCZ', b'CISO': 'a CISO', b'WBFS': 'a WBFS',
          b'PK\3\4': 'a ZIP', b'7z\xbc\xaf': 'a 7z', b'Rar!': 'a RAR'}
# SHA-256 of a whole image of the disc and of what it holds (disc_contents). That
# image's SHA-1 is the one published for the disc, 75edd3ddff41f125d1b4ce1a40378f1b565519e7.
ORIGINAL = {'GZ2E01': ('490ef919f413e00daedb4711777c3be05ef9afc12c7acca7675c721c9393c814',
                       'dce8f8676179d21e2a98f20c9dd36e16efee98e94cec6d3858e6ed5147e6aa93')}


def only_one(lock):
    """Holds the open file `lock` for this run; OSError: another one has it. It ends with the process."""
    if steps.WINDOWS:
        import msvcrt
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)


def disc_contents(disc, head, files):
    """The sum of the disc's program and files. Not of the space between them, which some tools empty."""
    start, = struct.unpack_from('>I', head, 0x420)
    disc.seek(start)
    program = struct.unpack('>64I', disc.read(256))
    length = max(at + count for at, count in zip(program[:18], program[36:54]))
    everything = hashlib.sha256(head[:32])
    for path, (at, count) in {'': (start, length), **files}.items():
        everything.update(f'{path}\0{count}\0'.encode())
        disc.seek(at)
        while count:
            part = disc.read(min(count, 1 << 20))
            if not part:
                raise ValueError('it ends early')
            everything.update(part)
            count -= len(part)
    return everything.hexdigest()


def open_disc(iso, any_contents, *, fingerprint=True):
    """{path: (offset, bytes)}, the SHA-256 of the disc image and the disc's name. One
    that is not the game's, or is damaged, stops the run with the reason."""
    with iso.open('rb') as disc:
        head = disc.read(0x440)
        for first, kind in PACKED.items():
            if head.startswith(first):
                stop(f'{iso.name} is {kind} file. Make a plain ISO of it first (Dolphin does it: right click on the game, Convert File)')
        if head[0x18:0x1c] == bytes.fromhex('5d1c9ea3'):
            stop(f'{iso.name} is a Wii disc. The GameCube disc of the game is needed')
        if len(head) < 0x440 or head[0x1c:0x20] != bytes.fromhex('c2339f3d'):
            stop(f'{iso.name} is not the image of a GameCube disc')
        name, title = head[:6].decode('latin1'), head[0x20:0x60].split(b'\0')[0].decode('latin1').strip()
        if name not in ('GZ2E01', 'GZ2P01'):
            stop(f'{iso.name} is another disc, {title} ({name}). Twilight Princess for GameCube is needed, from the USA (GZ2E01) or Europe (GZ2P01)')
        if head[6:8] != b'\0\0':
            stop(f'{iso.name} is revision {head[7]} of the game. Only revision 0 is known')
        again = 'Copy the disc again'
        try:
            files = read_fst(disc)
        except (ValueError, IndexError, RecursionError, struct.error):
            stop(f'{iso.name} is damaged: its file table cannot be read. {again}')
        size = disc.seek(0, os.SEEK_END)
        beyond = [path for path, (at, count) in files.items() if at + count > size]
        if beyond:
            stop(f'{iso.name} is cut short: {len(beyond)} of its {len(files)} files are not whole or not there, the first {beyond[0]}. {again}')
        if any(count > 64 << 20 for path, (_, count) in files.items() if path.lower().endswith('.arc')):
            stop('Unexpectedly large game archive. Check the disc image.')
        disc.seek(0)
        whole = hashlib.file_digest(disc, "sha256").hexdigest() if fingerprint or name in ORIGINAL else None
        known = ORIGINAL.get(name)
        if known and not any_contents and whole != known[0]:
            try:
                right = disc_contents(disc, head, files) == known[1]
            except (ValueError, struct.error):
                right = False
            if not right:
                stop(f'{iso.name} is damaged or was changed: its files are not those of the original disc. {again} '
                     '(--any-contents takes it as it is)')
    print(f'{iso.name}: {title} ({name}), ' + ('every file as on the original disc' if known and not any_contents else 'its files not compared with a known copy'), flush=True)
    return files, whole, name


def missing(codec, lz4):
    """What the converter's own programs are made with and is not on this computer, and how to get it."""
    sdk = Path(os.environ.get('DEVKITPRO', Path.home() / 'devkitpro'))
    for there, how in ((shutil.which('clang++'), 'clang++ is missing: xcode-select --install'),
                       ((sdk / 'libctru/include/3ds.h').is_file(), f'no libctru in {sdk}: install 3ds-dev of devkitPro, or say where it is with DEVKITPRO'),
                       ((codec / 'source/rg_etc1.cpp').is_file(), f'no source/rg_etc1.cpp in {codec}: --etc-codec says where the source of tex3ds is'),
                       ((lz4 / 'include/lz4hc.h').is_file(), f'no include/lz4hc.h in {lz4}: brew install lz4, or say where it is with --lz4')):
        if not there:
            return how
    return None


# For the desktop app (--progress-json): where each phase begins, in percent of the whole run, and what the person reads.
PHASES = {'programs': (2, 1, 'Preparing the conversion'), 'banks': (3, 47, 'Converting the models'),
          'banks read back': (50, 5, 'Checking the models'), 'detail levels': (55, 32, 'Preparing distant models'),
          'ready models': (87, 3, 'Preparing the models for the console'), 'data.twilight': (90, 9, 'Writing and checking data.twilight')}
# With the library almost every model is ready after the first of them.
WITH_LIBRARY = {'banks': (3, 81, 'Converting the models'), 'banks read back': (84, 1, 'Checking the models'), 'detail levels': (85, 2, 'Preparing distant models'),
                'ready models': (87, 1, 'Preparing the models for the console'), 'data.twilight': (88, 11, 'Writing and checking data.twilight')}
# Of the file that a disc gives, the SHA-256 of its head and index, which name every block of it by its sum,
# as it was when all of it was compared with that disc.
RESULTS = {}


def tell(event, **what):
    print(json.dumps(dict(event=event, **what)), file=sys.__stdout__, flush=True)


class Progress:
    """How far a phase of the run is: on a terminal one line that moves, in a log one for each tenth."""
    app = False
    phases = PHASES
    notice = None

    def __init__(self, label, steps, sizes):
        self.label, self.sizes, self.begin = label, sizes or dict.fromkeys(steps, 1), time.time()
        self.done, self.total, self.told = 0, sum(self.sizes[step] for step in steps), 0
        self.percent = None
        self.show()

    def show(self):
        if self.app:
            at, width, name = self.phases[self.label]
            percent = int(at + width * min(self.done, self.total) / max(self.total, 1))
            if percent != self.percent:
                self.percent = percent
                tell('progress', phase='cartridge', message=name, completed=percent, total=100)

    def add(self, step):
        self.done += self.sizes[step]
        if self.app:
            return self.show()
        spent = time.time() - self.begin
        left = spent * (self.total - self.done) / max(self.done, 1)
        line = f'  {self.label}: {100 * self.done // max(self.total, 1)} %, about ' + (f'{left / 60:.0f} min' if left > 90 else f'{left:.0f} s') + ' left'
        if sys.stdout.isatty():
            print('\r\x1b[K' + line * (self.done < self.total), end='', flush=True)
        elif self.done < self.total and 10 * self.done // self.total > self.told and spent > 5:
            self.told = 10 * self.done // self.total
            print(line, flush=True)

    def part(self, step, part):
        """`step` is that far, 0 to 1, and not done."""
        if self.app:
            done, self.done = self.done, self.done + self.sizes[step] * part
            self.show()
            self.done = done

    @classmethod
    def say(cls, budget):
        """What the person should know of the memory, when that changes."""
        notice = budget.notice()
        if cls.app and notice != cls.notice:
            cls.notice = notice
            tell('memory', message=notice, mode=budget.mode, workers=budget.now, free=budget.free)

    def end(self):
        if sys.stdout.isatty():
            print('\r\x1b[K', end='', flush=True)


class Queue:
    """The steps that wait, those of a group together: the archives of a stage have images in
    common, which a process that is at one of them still has. It goes on with its group; then it
    takes, of those nobody is at, the one with the most to do; and at the end it helps with one."""

    def __init__(self, steps, sizes, groups):
        self.sizes, self.groups, self.left = sizes or {}, groups or {}, {}
        for step in reversed(steps):  # the last one of a list comes first
            self.left.setdefault(self.group(step), []).append(step)
        self.load = {group: sum(self.sizes.get(step, 1) for step in its) for group, its in self.left.items()}

    def __len__(self):
        return sum(map(len, self.left.values()))

    def group(self, step):
        return self.groups.get(step, step)

    def back(self, step):
        """It has to be done again."""
        self.left.setdefault(self.group(step), []).append(step)
        self.load[self.group(step)] = self.load.get(self.group(step), 0) + self.sizes.get(step, 1)

    def take(self, last, busy):
        """The next step for the process that did `last`, or None."""
        group = self.group(last) if last else None
        if group not in self.left:
            at = {self.group(step) for step in busy}
            group = max([g for g in self.left if g not in at] or self.left, key=lambda g: self.load[g])
        step = self.left[group].pop()
        self.load[group] -= self.sizes.get(step, 1)
        if not self.left[group]:
            del self.left[group]
        return step


class Receipts:
    def __init__(self, work, iso, budget, common, tools=None):
        self.work, self.iso, self.budget, self.common, self.tools = work, iso, budget, common, tools
        self.started = time.time_ns()
        # The names of paths, the sums of files, the paths outside the work folder and the tables in `reads`.
        self.names, self.sums, self.outside, self.written = {}, {}, set(), set()
        for name in ('receipts', 'reads', 'banks', 'ready', 'levels', 'tools'):
            (work / name).mkdir(exist_ok=True)

    # Files of the converter go by their place in its tree and results by
    # theirs in the work folder, so neither has to stay where it was.
    def name(self, path):
        path = str(path)
        if path not in self.names:
            self.names[path] = next((prefix + str(Path(path).relative_to(folder)) for prefix, folder in (('work:', self.work), ('tree:', ROOT))
                                     if Path(path).is_relative_to(folder)), path)
        return self.names[path]

    def path(self, name):
        for prefix, folder in (('work:', self.work), ('tree:', ROOT)):
            if name.startswith(prefix):
                return folder / name[len(prefix):]
        return Path(name)

    def sum(self, name):
        """SHA-256 of a file or of a folder's list of names; None: not there."""
        if name not in self.sums:
            path = self.path(name)
            if path.is_dir():
                self.sums[name] = sum_of(sorted(n for n in os.listdir(path) if n not in ('__pycache__', '.DS_Store')))
            elif path.exists():
                with steps.patient(path.open, 'rb') as file:
                    self.sums[name] = hashlib.file_digest(file, 'sha256').hexdigest()
            else:
                self.sums[name] = None
        return self.sums[name]

    def forget(self, path):
        """`path` was written or removed: neither it nor its folder's list is what it was."""
        for changed in path, Path(path).parent:
            self.sums.pop(self.name(changed), None)

    def same(self, table):
        return all(self.sum(name) == value for name, value in table.items())

    def file(self, step):
        return self.work / 'receipts' / (step.replace('/', '~') + '.json')

    def given(self, function, arguments):
        return json.loads(json.dumps(dict(self.common, step=function, arguments=arguments)))

    def current(self, step, function, arguments):
        """The receipt of `step` if it would make the same again, else None."""
        try:
            receipt = json.loads(self.file(step).read_text())
            if function == 'archive':
                # Earlier versions saved integrity failures as unsupported
                # models. This applies to stage-dependent variants as well.
                for row in receipt['result']:
                    for form in (row, *row.get('variants', ())):
                        if (form.get('reason') or '').startswith(('Native image directory CRC', 'Native image payload CRC')):
                            return None
            table = receipt['read']
            if table not in self.tables: # many steps read the same files
                self.tables[table] = self.same(json.loads((self.work / 'reads' / (table + '.json')).read_text()))
        except (OSError, ValueError, KeyError):
            return None
        if receipt['given'] != self.given(function, arguments) or not self.tables[table] or not self.same(receipt['wrote']):
            return None
        return receipt

    def unchanged(self, paths):
        for path in paths:
            if os.path.exists(path) and os.stat(path).st_ctime_ns > self.started:
                stop(f'{path} changed while the conversion ran; run it again')

    def keep(self, step, function, arguments, result, read, wrote):
        # A step may have read one version and the sum be another's: looked at before the first
        # sum of a file and after the last step. What changes between has the old sum in its receipts.
        fresh = {path for path in read if path not in self.outside and not self.name(path).startswith('work:')}
        self.unchanged(fresh)
        self.outside |= fresh
        for path in wrote:
            self.forget(path)
        read = {name: self.sum(name) for name in map(self.name, read)}
        wrote = {name: self.sum(name) for name in map(self.name, wrote)}
        if None in wrote.values():
            stop(f'{step}: a file it wrote is gone; run it again')
        receipt = dict(given=self.given(function, arguments), read=sum_of(read), wrote=wrote, result=result)
        if receipt['read'] not in self.written: # many steps read the same files
            steps.whole(self.work / 'reads' / (receipt['read'] + '.json'), json.dumps(read, indent=0).encode())
            self.written.add(receipt['read'])
        steps.whole(self.file(step), json.dumps(receipt).encode())
        return receipt

    def process(self):
        """A new process for steps, and the pipe to it. A pool of concurrent.futures
        never ends if one of its processes is stopped in the middle of sending
        a result: a thread of it waits for the rest."""
        pipe, far = multiprocessing.Pipe()
        multiprocessing.get_context('spawn').Process(target=steps.serve, args=(far, str(self.work), str(self.iso), self.budget.threads, self.tools and str(self.tools), self.budget.room())).start()
        far.close()
        return pipe

    def run(self, label, wanted, *, alone=(), before=None, sizes=None, groups=None):
        """The receipts of `wanted`, {step: (function, *arguments)}: those that hold,
        and new ones for the others. alone: the steps, or True for all, that have a process of
        their own, so that their receipts name no file of another's. sizes: how long each step takes
        beside the others. groups: {step: its group}, for Queue."""
        begin = time.time()
        self.tables = {}  # the phase before may have written what these steps read
        done = {step: self.current(step, function, arguments) for step, (function, *arguments) in wanted.items()}
        stale = [step for step, receipt in done.items() if not receipt]
        for step in stale:
            self.file(step).unlink(missing_ok=True)
        if before:
            before(done)
        apart = lambda step: alone is True or step in alone
        progress = Progress(label, stale, sizes)
        waiting, idle, busy, again = Queue(stale, sizes, groups), {}, {}, set()
        last_check = last_log = None
        try:
            while waiting or busy:
                now = time.monotonic()
                if Progress.app and (self.work / 'stop.request').is_file():
                    stop('Conversion paused. Choose the same disc image to resume.')
                if last_check is None or now - last_check >= 1:
                    last_check = now
                    self.budget.look(len(busy))
                    progress.say(self.budget)
                    if self.budget.free is not None and self.budget.free < 384 and not busy:
                        stop('Low available memory. Close other applications and resume with the same disc.')
                    if last_log is None or now - last_log >= 15:
                        last_log = now
                        print(f'{label}: {self.budget.free} MiB available, {self.budget.now} of {self.budget.most} at a time, running {list(busy.values())}', flush=True)
                    # Those that wait hold as much as those at work.
                    while idle and len(busy) + len(idle) > self.budget.now:
                        idle.popitem()[0].close()
                while waiting and len(busy) < self.budget.now:
                    pipe, last = idle.popitem() if idle else (None, None)
                    step = waiting.take(last, busy.values())
                    if pipe and apart(step):
                        pipe.close()
                        pipe = None
                    pipe = pipe or self.process()
                    busy[pipe] = step
                    try:
                        pipe.send(wanted[step])
                    except OSError:
                        pass  # it ended: its pipe says so below
                for pipe in multiprocessing.connection.wait(busy, timeout=1):
                    step = busy[pipe]
                    try:
                        message = pipe.recv()
                    except (EOFError, OSError):
                        message = 'its process ended', None
                    if isinstance(message, steps.Part):
                        progress.part(step, message)
                        continue
                    del busy[pipe]
                    error, made = message
                    if isinstance(error, steps.RejectedBank):
                        key, reason = error.args
                        raise steps.RejectedBank(key, f'{step}: {reason}')
                    if error and (error == 'its process ended' or error.startswith('MemoryError')):
                        # The system ends the process that needs the most when no memory is left.
                        print(f'{step}: {error}, {forge_limits.available_memory()} MiB available', flush=True)
                        pipe.close()
                        if not self.budget.fewer() and step in again:
                            stop(forge_limits.LOW)
                        again.add(step)
                        waiting.back(step)
                        continue
                    if error:
                        stop(f'{step}: {error}')
                    done[step] = self.keep(step, wanted[step][0], list(wanted[step][1:]), *made)
                    if apart(step):
                        pipe.close()
                    else:
                        idle[pipe] = step
                    progress.add(step)
        finally:
            progress.end()
            for process in multiprocessing.active_children():
                process.terminate()
                process.join()
        self.unchanged(self.outside)
        kept = f', {len(done) - len(stale)} up to date' if len(stale) < len(done) else ''
        print(f'{label}: {len(stale)} made{kept}, {time.time() - begin:.0f} s', flush=True)
        return done


def finished(given, files, receipts):
    """The conversions that --banks names, a later one over an earlier:
    {archive: its report rows}, {bank key: its file}."""
    taken, banks = {}, {}
    for folder, *reports in given:
        if not reports:
            stop(f'--banks {folder}: name its reports too, what compile_native_assets.py wrote with --report')
        its, rows, there = {}, [], {path.stem: path.resolve() for path in Path(folder).glob('*.dna')}
        for report in reports:
            try:
                rows += json.loads(Path(report).read_text())['models']
            except (OSError, ValueError, KeyError, TypeError):
                stop(f'{report} is not a report of compile_native_assets.py')
        named = {form['bank_key']: row for row in rows for form in (row, *row.get('variants', ())) if form.get('bank_key')}
        of = lambda key: f"{named[key]['archive']}/{named[key]['model']}"
        if foreign := {row['archive'] for row in rows} - files.keys():
            stop(f'the reports with {folder} are of another disc: this one has no {min(foreign)}')
        if gone := named.keys() - there.keys():
            stop(f'{folder} lacks {len(gone)} of the {len(named)} banks its reports name, the first of {min(map(of, gone))}')
        if more := there.keys() - named.keys():
            stop(f'{len(more)} of the {len(there)} banks in {folder} are in none of the reports given with it: name every report of that conversion')
        for row in rows:
            its.setdefault(row['archive'], {})[row['model'], row['source_sha256']] = row
            for form in (row, *row.get('variants', ())):
                if form.get('native_sha256') and receipts.sum(receipts.name(there[form['bank_key']])) != form['native_sha256']:
                    stop(f"{there[form['bank_key']]} is not the bank that its report tells of, {row['archive']}/{row['model']}: "
                         'damaged, or of another conversion')
        taken.update({archive: list(models.values()) for archive, models in its.items()})
        banks.update({key: there[key] for key in named})
        print(f'{folder}: {len(named)} banks, for the models of {len(its)} archives', flush=True)
    return taken, banks


def convert(iso, output, work, budget, codec, lz4, keep_texels, any_contents, given, tools=None):
    import cook_models  # here, as native_mesh_levels in finish_banks
    files, contents, disc = open_disc(iso, any_contents)
    if tools:
        import forge_core
        whole = (tools / forge_core.name()).is_file()
        given_programs = [steps.program(tools, one) for one in steps.READY] + ([tools / forge_core.name(), steps.KNOWN] if whole else [])
        compiler = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in given_programs}
        if whole:
            Progress.phases = WITH_LIBRARY
    else:
        whole = False
        compiler = subprocess.run(['clang++', '--version'], capture_output=True, text=True, check=True).stdout
    common = dict(disc=contents, python=sys.version, compiler=compiler, devkitpro=os.environ.get('DEVKITPRO'))
    receipts = Receipts(work, iso, budget, common, tools)
    taken, theirs = finished(given, files, receipts)

    first = {} if tools else receipts.run('programs', {'converters': ('converters', str(codec)), 'writer': ('writer', str(lz4))}, alone=True)

    def only(folder, *done):
        """A bank that no receipt answers for is an older converter's, or half of one."""
        known = {name for receipt in done if receipt for name in receipt['wrote']}
        for path in (work / folder).iterdir():
            if receipts.name(path) not in known:
                steps.patient(path.unlink)
                receipts.forget(path)
    beside = lambda: (receipts.current('archive' + name, 'archive', [name]) for name in taken)  # for a run without --banks

    def start_over(done):
        for folder in 'banks', 'ready':
            only(folder, *done.values(), *beside())
    archives = sorted((name for name in files if name.lower().endswith('.arc') and name not in taken),
                      key=lambda name: (-files[name][1], name)) # the longest first: the last ones to finish are short
    sizes = {'archive' + name: files[name][1] for name in archives}
    # The small banks beside them: the looks of the screens take one process about as long as this share of the models.
    small = {'looks': sum(sizes.values()) // (150 if whole else 16), 'images': 1, 'clouds': 1, 'grass': 1}
    stages = {'archive' + name: name.split('/')[3] for name in archives if name.startswith('/res/Stage/')}
    for attempt in range(2):
        made = receipts.run('banks', {**{step: (step,) for step in small}, **{'archive' + name: ('archive', name) for name in archives}},
                            alone=() if whole else small, before=start_over, sizes=small | sizes, groups=stages)
        first |= {step: made.pop(step) for step in small}
        reported = {**taken, **{name: made['archive' + name]['result'] for name in archives}}
        rows = [row for name in sorted(reported) for row in reported[name]]
        for row in rows:
            if 'bank_key' not in row:
                print(f"  no bank: {row['archive']}/{row['model']}: {row['reason']}")
        # In groups: a process of its own for each archive takes longer to start than to read.
        groups = {}
        for name in archives:
            if any(not form.get('finished') for form in steps.forms(reported[name])):
                groups.setdefault(f'inspect{zlib.crc32(name.encode()) % 32:02}', {})[name] = reported[name]
        if not groups:
            break
        try:
            receipts.run('banks read back', {step: ('inspect', its) for step, its in sorted(groups.items())}, alone=True)
            break
        except steps.RejectedBank as error:
            # All readers have exited. Remove only the failed generated file.
            # Its absence invalidates every archive receipt that shares it.
            # The failed inspection has no receipt and must run again.
            key, reason = error.args
            if not re.fullmatch('[0-9a-f]{64}', key) or key in theirs:
                stop(reason)
            failed = work / 'banks' / (key + '.dna')
            if not any(receipts.name(failed) in result['wrote'] for result in made.values()):
                stop(reason)
            steps.patient(lambda: failed.unlink(missing_ok=True))
            receipts.forget(failed)
            if attempt:
                stop(f'{reason} (failed again after rebuilding from the disc)')
            print(f'{reason}. Rebuilding {key} from the disc and checking again.', flush=True)

    wrote = {name: receipts.path(name) for receipt in made.values() for name in receipt['wrote']}
    # Every model that is ready: the length of its file, and its two parts.
    models, version = {}, None
    refused = {}
    for form in steps.forms(rows):
        key = form['bank_key']
        if form.get('refused'):
            refused[key] = form['refused']
        elif form.get('finished'):
            models[key] = form['bytes'], f'{steps.pack_of(work, key)}|cpu', f'{steps.pack_of(work, key)}|gpu'
    if wrong := {key: why for key, why in refused.items() if key not in cook_models.TOO_LARGE or why != 'Mesh handles'}:
        stop(f'{len(wrong)} models were refused, the first {min(wrong)}: {wrong[min(wrong)]}')
    # And those that the library did not know, the long way.
    banks = {path.stem: path for path in wrote.values() if path.suffix == '.dna'} | theirs
    if banks:
        made, version = finish_banks(receipts, work, files, rows, banks, only)
        models |= made
    version = version or cook_models.version()

    lines = [('iso', iso), ('model-version', version)]
    lines += [('keep-texels',)] if keep_texels else []
    lines += [('model', key, *models[key]) for key in sorted(models)]
    # A model that borrows images is ready once for each lender, under other names than its own.
    variants, borrowers = set(), {}
    for row in rows:
        forms = [(v['provider'], v.get('bank_key')) for v in row.get('variants', ())]
        if row.get('stage_dependencies') and not forms:
            forms = [('stage:' + row['archive'].split('/')[3], row['bank_key'])]
        for provider, key in forms:
            if key in models:
                borrowers[row['source_sha256']] = models[key][0]
                if provider.startswith('stage:'):
                    variants.add((row['source_sha256'], provider[6:], key))
    lines += [('model', key, size, '-', '-') for key, size in sorted(borrowers.items()) if key not in models]
    lines += [('variant', *v) for v in sorted(variants)]
    lines += [('bank', receipts.path(name).name, receipts.path(name)) for step in small for name in first[step]['wrote']]
    plan = steps.whole(work / 'plan.txt', ''.join('\t'.join(map(str, line)) + '\n' for line in lines).encode())
    # The sum of everything that the plan names, and of who writes it.
    parts = {receipts.name(Path(path.split('|')[0])) for _, *both in models.values() for path in map(str, both)}
    parts = sum_of([{name: receipts.sum(name) for name in sorted(parts)}, [first[step]['wrote'] for step in small], first['writer']['wrote'] if 'writer' in first else None])
    receipts.run('data.twilight', {'file': ('file', str(plan), str(output), parts, None if keep_texels else RESULTS.get(disc))}, alone=True)


def finish_banks(receipts, work, files, rows, banks, only):
    """The ready models of these banks, {key: (length of its file, its two parts)}, and the version of their layout."""

    def gather(folder, packs):
        """For steps that are to be made: these banks in one folder, as links, for some may lie in another."""
        def place(new, path):
            if not steps.WINDOWS:
                return new.symlink_to(path)
            try:  # Windows keeps symbolic links for administrators
                os.link(path, new)
            except OSError:
                shutil.copyfile(path, new)

        def link(done):
            if not all(done.values()):
                steps.empty(work / folder)
                for key, path in packs.items():
                    place(work / folder / (key + '.dna'), path)
                receipts.forget(work / folder)
        return link
    sums = lambda packs: {key: receipts.sum(receipts.name(path)) for key, path in packs.items()}

    # A bank again, with lists of fewer triangles for when its model is small.
    import native_mesh_levels  # here: the processes of all steps run what stands above, and a receipt names every module
    known, owned = sums(banks), {}
    for name, its in native_mesh_levels.owners(rows).items():
        if its := {key: one for key, one in its.items() if key in banks}:
            owned[name] = its
    sizes = {'levels' + name: sum(banks[key].stat().st_size for key in its) for name, its in owned.items()}
    wanted = {'levels' + name: ('levels', name, {key: (*one, known[key]) for key, one in its.items()}) for name, its in owned.items()}
    levels = receipts.run('detail levels', dict(sorted(wanted.items(), key=lambda step: (-sizes[step[0]], step[0]))),
                          before=lambda done: (only('levels', *done.values()), gather('bare', banks)(done)), sizes=sizes)
    looked = {key: (name, row) for name, its in owned.items() for key, row in levels['levels' + name]['result'].items()}
    bigger = [row['bytes'] for _, row in looked.values() if 'bytes' in row]
    print(f'  {len(bigger)} of {len(looked)} models with lists of fewer triangles, {sum(bigger)} bytes')
    for key, (name, row) in sorted(looked.items(), key=lambda one: (one[1][0], one[0])):
        if 'skipped' in row:
            print(f"  always whole: {name}/{owned[name][key][0]}: {row['skipped']}")
    packs = banks | {Path(name).stem: receipts.path(name) for receipt in levels.values() for name in receipt['wrote']}
    # One row for each: the others of the disc are ready already.
    named = {form['bank_key']: dict(archive=row['archive'], model=row['model'], source_sha256=row['source_sha256'], bank_key=form['bank_key'])
             for row in rows for form in steps.forms([row]) if form['bank_key'] in packs}
    report = steps.whole(work / 'report.json', json.dumps(dict(models=[named[key] for key in sorted(named)])).encode())
    result = receipts.run('ready models', {'models': ('models', str(report), sum_of(sums(packs)))}, alone=True, before=gather('packs', packs))['models']['result']
    return {key: (size, work / 'models' / (key + '.cpu'), work / 'models' / (key + '.gpu')) for key, size in result['bytes'].items()}, result['version']


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--iso', type=Path, required=True)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--work', type=Path, default=Path.home() / '.cache/dusklight/data-twilight', help='folder for the results of the steps (3 GB)')
    parser.add_argument('--jobs', type=int, help='no more processes at a time than this; the file is the same for any number')
    parser.add_argument('--memory', choices=forge_limits.MODES, default='automatic', help='low: one process at a time; fast: as many as the computer has room for')
    parser.add_argument('--banks', action='append', nargs='+', default=[], metavar=('FOLDER', 'REPORT'),
                        help='the .dna banks of a finished conversion and its reports, all of them; again for another one, which goes over the first')
    parser.add_argument('--keep-texels', action='store_true', help='leave the pictures inside the models of the disc, which the native renderer never reads')
    parser.add_argument('--any-contents', action='store_true', help='convert a disc image whose files are not those of the original disc')
    parser.add_argument('--etc-codec', type=Path, default=Path.home() / 'dkp-work/src-tools/tex3ds', help='tex3ds source tree with rg_etc1')
    parser.add_argument('--lz4', type=Path, default=Path('/opt/homebrew/opt/lz4'), help='where include/lz4hc.h and lib/liblz4.a are')
    parser.add_argument('--tools', type=Path, help='folder of the converter\'s programs, ready made (Tools/converter/twilight_tools.py); nothing is compiled')
    parser.add_argument('--progress-json', action='store_true', help='one JSON event a line, for the desktop app')
    args = parser.parse_args()
    if not args.progress_json:
        return run(args)
    Progress.app = True
    try:
        if args.output.exists():
            stop('the output already exists')
        tell('progress', phase='cartridge', message='Reading the disc', completed=0, total=100)
        with contextlib.redirect_stdout(sys.stderr):
            run(args)
    except SystemExit as error:
        tell('error', message=str(error.code).removeprefix('data_twilight.py: '))
        return 1
    tell('complete', output=str(args.output), bytes=args.output.stat().st_size)
    return 0


def run(args):
    begin = time.time()
    if not args.iso.is_file():
        stop(f'no disc image {args.iso}')
    if not args.output.parent.is_dir() or args.output.resolve() == args.iso.resolve():
        stop(f'cannot write {args.output}')
    if args.tools and (gone := [name for name in steps.READY if not steps.program(args.tools, name).is_file()]):
        stop(f'{args.tools} lacks {gone[0]}')
    if not args.tools and (why := missing(args.etc_codec, args.lz4)):
        stop(why)
    work = args.work.resolve()
    work.mkdir(parents=True, exist_ok=True)
    cpus = getattr(os, 'process_cpu_count', os.cpu_count)() or 1
    forge_limits.lean()
    budget = forge_limits.Budget(args.memory, cpus, args.jobs)
    budget.look()
    print(f'{sys.platform}, {cpus} CPUs, {budget.free} MiB available, memory mode {budget.mode}: up to {budget.most} processes, {budget.now} now', flush=True)
    Progress.say(budget)
    with (work / 'lock').open('w') as lock:
        try:
            only_one(lock)
        except OSError:
            stop(f'another conversion is using {work}')
        steps.empty(work / 'tmp')
        # A .pyc answers for its source by date and length alone; this run compiles its own.
        os.environ['PYTHONPYCACHEPREFIX'] = str(work / 'tmp/pycache')
        output = args.output.resolve()
        try:
            convert(args.iso.resolve(), output, work, budget, args.etc_codec.resolve(), args.lz4, args.keep_texels, args.any_contents, args.banks,
                    args.tools and args.tools.resolve())
        except KeyboardInterrupt:
            steps.unfinished(output, work).unlink(missing_ok=True)
            stop('interrupted; the same command goes on from here')
        shutil.rmtree(work / 'tmp', ignore_errors=True)
    print(f'{args.output}: {args.output.stat().st_size} bytes, compared with the disc, {time.time() - begin:.0f} s. It goes in /3ds/zeldatp/ on the SD card')
    return 0


if __name__ == '__main__':
    sys.exit(main())
