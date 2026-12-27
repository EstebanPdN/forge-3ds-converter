"""Validate cartridge dumps and package supported Wind Waker discs locally."""
from pathlib import Path
import hashlib
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
from disc_tools import disc_layout, exact, identity, publish, require

MINISH = {'b4bd50e4131b027c334547b4524e2dbbd4227130': 'USA',
          'cff199b36ff173fb6faf152653d1bccf87c26fb7': 'Europe'}
WAKER = {b'GZLE01\0\0': '8d28bab68bb5078c38e43f29206f0bd01f7e7a67',
         b'GZLP01\0\0': '9395f87830261193a3872db4b69f580303f7c4d6'}
WRONG = 'Choose the USA (GZLE01) or European (GZLP01) GameCube disc of The Wind Waker, revision 0.'


def minish(source, output, report):
    report('Verifying your Game Boy Advance ROM', 10)
    with source.open('rb') as rom:
        before = identity(rom)
        require(before[2] == 16 << 20, 'Choose a 16 MiB USA or European ROM of The Minish Cap.')
        digest = hashlib.file_digest(rom, 'sha1').hexdigest()
        require(digest in MINISH, 'The Minish Cap needs an unmodified USA or European ROM.')
        if output.exists() and source.samefile(output):
            return MINISH[digest]
        report('Checking the copy for your SD card', 60)
        with tempfile.TemporaryDirectory(dir=output.parent) as folder:
            staging = Path(folder) / output.name
            rom.seek(0)
            with staging.open('wb') as out:
                shutil.copyfileobj(rom, out, 1 << 20)
            with staging.open('rb') as copy:
                require(hashlib.file_digest(copy, 'sha1').hexdigest() == digest and identity(rom) == before,
                        'The ROM changed during conversion.')
            publish(staging, output)
    return MINISH[digest]


def check_waker(disc, game, files, path):
    with path.open('rb') as result:
        magic, version, region, count, first, size, names, fmt, total, length, a, b, flag, checksum = struct.unpack(
            '<8sI8s11I', exact(result, 0, 64))
        require((magic, version, region, fmt, total, length, a, b, flag) ==
                (b'WW3DSDAT', 1, game, 3, len(files), identity(result)[2], 0, 0, 0x31524b57),
                'Incomplete data.waker.')
        require(3 <= count <= 65535 and first == 64 and names == first + count*12 and 0 < size <= 1 << 20,
                'Invalid data.waker table.')
        rows = list(struct.iter_unpack('<III', exact(result, first, count*12)))
        ref = 2166136261
        for tag, start, n in rows:
            for word in (start, n):
                ref = ((ref ^ word) * 16777619) & 0xffffffff
        require(ref == checksum and rows[0] == (1 << 31, 0, count), 'Damaged data.waker index.')
        for i, name, original, amount in files:
            tag, start, n = rows[i]
            require(tag < size and start >= names + size and start % 512 == 0 and 0 < n <= length-start,
                    'Missing or incomplete game resource.')
            if name.endswith((b'.thp', b'.aw', b'.afc', b'.adp')):
                require(amount == n, 'Incomplete stream.')
                for offset in range(0, amount, 1 << 20):
                    part = min(1 << 20, amount - offset)
                    require(exact(disc, original + offset, part) == exact(result, start + offset, part),
                            'Stream verification failed.')
        _, start, n = rows[-1]
        parts = 60 if game.startswith(b'GZLP') else 56
        require(struct.unpack('<4sHHI', exact(result, start, 12)) == (b'WPRT', 3, parts, n), 'Incomplete native resources.')


def windwaker(source, output, report):
    sys.path.insert(0, str(Path(__file__).parent / 'zeldatp/Tools/3ds'))
    from forge_limits import Budget
    from disc_tools import emit
    budget = Budget(os.environ.get('FORGE_MEMORY', 'automatic'), os.cpu_count() or 1, 8)
    workers = budget.look()
    if budget.notice():
        emit('memory', 'memory', message=budget.notice(), workers=workers)
    program = Path(__file__).with_name('wwconvert.exe' if os.name == 'nt' else 'wwconvert')
    report('Checking the disc and its region', 1)
    with source.open('rb') as disc:
        before = identity(disc)
        _, files, dol = disc_layout(lambda a,n: exact(disc,a,n), before[2], WAKER, WRONG)
        game = exact(disc, 0, 8)
        require(dol[1] <= 16 << 20 and hashlib.sha1(exact(disc, *dol)).hexdigest() == WAKER[game], WRONG)
        paths = {path for _, path, _, size in files if size}
        require({b'/thpdemo/title_loop.thp', b'/thpdemo/end_st_epilogue.thp'} <= paths, 'Missing movies on the disc.')
        region = 'PAL' if game.startswith(b'GZLP') else 'USA'
        require(shutil.disk_usage(output.parent).free >= 1500 << 20, 'Free 1.5 GiB for data.waker.')
        with tempfile.TemporaryDirectory(dir=output.parent) as folder:
            staging = Path(folder) / 'data.waker'
            with subprocess.Popen([program, 'pack', source, staging, str(workers)], stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, encoding='utf-8', errors='replace') as child:
                problem = None
                for line in child.stdout:
                    match = re.match(r'\s*(\d+) %', line)
                    if match:
                        report('Converting the ' + region + ' disc', 2 + 92 * int(match[1]) // 100)
                    elif line.strip() and not problem:
                        problem = line.strip()[:180]
            require(child.returncode == 0, problem or 'Could not write data.waker.')
            report('Verifying models, audio and movies', 96)
            check_waker(disc, game, files, staging)
            with source.open('rb') as current:
                require(identity(current) == before == identity(disc), 'The disc changed during conversion.')
            report('Saving data.waker', 99)
            publish(staging, output)
        return region
