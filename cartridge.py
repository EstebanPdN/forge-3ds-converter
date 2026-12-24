"""Adapt the game packers to the desktop progress protocol."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile

# The packaged interpreter runs in isolated mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from disc_tools import emit, publish


def twilight_princess(iso, output):
    """Twilight Princess 3D's data.twilight, by the game's own converter in a process of its own.

    What a stopped conversion had made stays in FORGE_WORK, and the next one goes on from it.
    """
    engine = Path(__file__).resolve().parent / 'zeldatp'
    work = Path(os.environ['FORGE_WORK'])
    work.mkdir(parents=True, exist_ok=True)
    if min(shutil.disk_usage(folder).free for folder in (work, output.parent)) < 5e9:
        raise OSError('The conversion needs 5 GB of free space.')
    memory = os.sysconf('SC_PAGE_SIZE') * os.sysconf('SC_PHYS_PAGES')
    jobs = max(1, min(os.cpu_count() - 2, memory // 2 ** 31))
    log = work / 'conversion.log'
    reason = None
    with log.open('w') as errors, subprocess.Popen(
            [sys.executable, '-IB', engine / 'Tools/3ds/data_twilight.py', '--iso', iso, '--output', output, '--work', work,
             '--tools', engine / 'programs', '--jobs', str(jobs), '--progress-json'],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, text=True) as child:
        for line in child.stdout:
            if not line.startswith('{'):  # its programs' own summaries, between the events
                errors.write(line)
                continue
            event = json.loads(line)
            if event['event'] == 'error':
                reason = event['message']
            elif event['event'] == 'progress':
                print(line, end='', flush=True)
    if child.returncode or not output.is_file():
        raise RuntimeError(reason or f'The conversion stopped. The reason is at the end of {log}')
    shutil.rmtree(work, ignore_errors=True)


def convert(port, source, output):
    if os.path.lexists(output):
        raise FileExistsError('The output already exists.')
    last = None

    def report(phase, percent):
        nonlocal last
        state = phase, min(99, percent)
        if state != last:
            emit('progress', 'cartridge', state[1], 100, phase)
            last = state

    if port == 'mk64':
        from mk64 import core
        core.convert(source, output, report)
    elif port == 'zeldatp':
        from gamecube import gamecube_iso
        with gamecube_iso(port, source, report) as iso:
            twilight_princess(iso, output)
    elif port == 'worms':
        from gamecube import gamecube_iso
        from worms_pack import pack
        with gamecube_iso(port, source, report) as iso:
            pack(iso, output, report)
    elif port == 'sm64ds':
        from sm64ds import core

        def progress(label, done, total):
            report(label, core.overall_percent(label, done, total))

        # The original DS packer replaces the requested destination. Give it a
        # private target and publish the verified bytes with no-replace semantics.
        with tempfile.TemporaryDirectory(dir=output.parent, prefix='.forge-sm64ds-') as temp:
            staging = Path(temp) / output.name
            core.convert(source, staging, progress)
            publish(staging, output)
    else:
        raise ValueError('Unknown game.')
    size = output.stat().st_size
    emit('complete', 'complete', size, size, 'Game data verified', output=str(output), bytes=size)


if __name__ == '__main__':
    try:
        convert(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
    except Exception as error:
        emit('error', 'error', message=str(error))
        sys.exit(1)
