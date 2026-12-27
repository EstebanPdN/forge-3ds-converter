"""Adapt the game packers to the desktop progress protocol."""
from pathlib import Path
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

# The packaged interpreter runs in isolated mode.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from disc_tools import emit, publish


def twilight_princess(iso, output):
    """Keep failed work for resume. Publish only a verified file into an empty slot."""
    engine = Path(__file__).resolve().parent / 'zeldatp'
    work = Path(os.environ['FORGE_WORK'])
    work.mkdir(parents=True, exist_ok=True)
    (work / 'stop.request').unlink(missing_ok=True)
    log = work / 'conversion.log'
    if log.is_file():
        log.replace(work / 'conversion.previous.log')
    with log.open('a', encoding='utf-8', buffering=1) as errors:
        print(f'Forge {os.environ.get("FORGE_VERSION", "development")} · {sys.platform} · {time.ctime()}', file=errors)
        try:
            if min(shutil.disk_usage(folder).free for folder in (work, output.parent)) < 5e9:
                raise OSError('The conversion needs 5 GB of free space.')
            with tempfile.TemporaryDirectory(dir=output.parent, prefix='.forge-tp-') as temp:
                staging = Path(temp) / 'data.twilight'
                run_engine(engine, work, iso, staging, errors)
                publish(staging, output)
        except Exception as error:
            print(f'Conversion stopped: {error}', file=errors)
            error.has_log = True
            raise
    shutil.rmtree(work, ignore_errors=True)


def run_engine(engine, work, iso, output, errors):
    reason = None
    with subprocess.Popen(
            [sys.executable, '-IB', '-X', 'utf8', engine / 'Tools/3ds/data_twilight.py', '--iso', iso, '--output', output, '--work', work,
             '--tools', engine / 'programs', '--memory', os.environ.get('FORGE_MEMORY', 'automatic'), '--progress-json'],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors, encoding='utf-8', errors='replace') as child:
        for line in child.stdout:
            try:
                event = json.loads(line) if line.startswith('{') else None
            except json.JSONDecodeError:
                event = None
            if not isinstance(event, dict):
                errors.write(line)
            elif event.get('event') == 'error':
                reason = event['message']
            elif event.get('event') == 'memory':
                print(line, end='', flush=True)
            elif event.get('event') == 'progress':
                print(f"{time.strftime('%H:%M:%S')} {event['completed']}% {event['message']}", file=errors)
                print(line, end='', flush=True)
    if child.returncode or not output.is_file():
        if child.returncode == -9:
            reason = 'The system killed the converter. Check available RAM before resuming.'
        raise RuntimeError(reason or f'The converter stopped (exit {child.returncode}). See conversion.log for details.')


def convert(port, source, output):
    if os.path.lexists(output) and not (port == 'minish' and output.exists() and source.samefile(output)):
        raise FileExistsError('The output already exists.')
    last = None

    def report(phase, percent):
        nonlocal last
        state = phase, min(99, percent)
        if state != last:
            emit('progress', 'cartridge', state[1], 100, phase)
            last = state

    region = None
    if port == 'minish':
        from prepare import minish
        region = minish(source, output, report)
    elif port == 'windwaker':
        from prepare import windwaker
        from gamecube import gamecube_iso
        with gamecube_iso(port, source, report) as iso:
            region = windwaker(iso, output, report)
    elif port == 'mk64':
        from mk64 import core
        core.convert(source, output, report)
    elif port == 'zeldatp':
        if sys.platform.startswith('linux'):
            os.nice(5)  # let interactive applications run first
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
    emit('complete', 'complete', size, size, 'Game data verified', output=str(output), bytes=size, region=region)


if __name__ == '__main__':
    try:
        convert(sys.argv[1], Path(sys.argv[2]), Path(sys.argv[3]))
    except Exception as error:
        emit('error', 'error', message=str(error), hasLog=getattr(error, 'has_log', False))
        sys.exit(1)
