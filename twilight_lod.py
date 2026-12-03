"""zelda.lod beside zelda.twilight: DuskLight's model levels of detail.

The bundled WebAssembly builder (model_lod/) runs the DuskLight developer
tool on the finished zelda.twilight, then the runtime's own store reader
checks the result before it is published with no-replace semantics.
"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

from twilight_pack import publish, require

HERE = Path(__file__).resolve().parent
NAME = 'zelda.lod'


def component(name):
    """Beside this file in a package; model_lod/ or Build/model-lod/ in the repository."""
    for folder in (HERE, HERE / 'model_lod', HERE / 'Build/model-lod'):
        if (folder / name).is_file():
            return folder / name
    raise ValueError('Missing level-of-detail component: ' + name)


def javascript(runner):
    """The app's Electron binary as Node (FORGE_NODE), else a Node on PATH."""
    node = os.environ.get('FORGE_NODE') or shutil.which('node')
    require(bool(node) and Path(node).is_file(), 'No JavaScript runtime is available to build zelda.lod.')
    return [node, str(runner)], dict(os.environ, ELECTRON_RUN_AS_NODE='1')


def events(command, env, folder):
    """Runs the runner; yields its JSON lines; raises with its error on failure."""
    errors = folder / 'runner.err'
    with errors.open('w+b') as stderr:
        child = subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=stderr,
                                 env=env, text=True, encoding='utf-8')
        failure = None
        with child.stdout:
            for line in child.stdout:
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if event.get('event') == 'error':
                    failure = event.get('message') or 'unknown error'
                else:
                    yield event
        code = child.wait()
        stderr.seek(0)
        detail = stderr.read()[-300:].decode('utf-8', 'replace').strip()
    require(code == 0 and failure is None, failure or detail or f'The level-of-detail runner stopped with code {code}.')


def build_lod(bundle, output, progress=None):
    """Writes output (zelda.lod) from bundle (zelda.twilight); returns a summary."""
    require(not os.path.lexists(output), 'The output already exists: ' + output.name)
    runner, builder, checker = map(component, ('lod_runner.cjs', 'model_lod_build.wasm', 'model_lod_check.wasm'))
    command, env = javascript(runner)
    started = time.monotonic()
    with tempfile.TemporaryDirectory(dir=output.parent, prefix='.forge-lod-') as temp:
        folder = Path(temp)
        work = folder / 'work'
        work.mkdir()
        summary = None
        for event in events([*command, 'build', str(builder), str(bundle), str(work)], env, folder):
            if event['event'] == 'progress' and progress:
                progress('lod', event['completed'], event['total'])
            elif event['event'] == 'complete':
                summary = event
        store = work / NAME
        require(summary is not None and store.is_file() and store.stat().st_size == summary['bytes'],
                'The level-of-detail builder did not finish its file.')
        if progress:
            progress('lod-check', 0, 1)
        verdict = None
        for event in events([*command, 'check', str(checker), str(store)], env, folder):
            if event['event'] == 'complete':
                verdict = event
        require(verdict is not None and verdict.get('models') == summary['records'],
                'zelda.lod did not read back with the game\'s reader.')
        with store.open('r+b') as stream:
            os.fsync(stream.fileno())
        publish(store, output)
    return {'records': summary['records'], 'bytes': summary['bytes'], 'shapes': verdict['shapes'],
            'seconds': round(time.monotonic() - started, 1), 'peak_bytes': summary.get('peakBytes')}
