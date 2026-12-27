#!/usr/bin/env python3
"""Twilight Princess 3D: the vendored engine is whole, converts a made-up disc on this computer, and what
it says reaches the app. No game data: test_data/made_disc.iso.gz is noise in the shape of a disc, made by
Tools/3ds/test_data_twilight.py of the game's repository."""
import gzip
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
ENGINE = HERE / 'engines/zeldatp'
TARGET = {('darwin', 'arm64'): 'mac-arm64', ('darwin', 'x86_64'): 'mac-intel', ('win32', 'AMD64'): 'windows-x64',
          ('linux', 'x86_64'): 'linux-x64'}.get((sys.platform, platform.machine()))


def backend_in(folder):
    """The parts of the app that convert, as build.py puts them together for this computer."""
    backend = folder / 'backend'
    backend.mkdir()
    for part in ('cartridge.py', 'gamecube.py', 'disc_tools.py'):
        shutil.copy2(HERE / part, backend)
    shutil.copytree(ENGINE, backend / 'zeldatp', ignore=shutil.ignore_patterns('programs'))
    shutil.copytree(ENGINE / 'programs' / TARGET, backend / 'zeldatp/programs')
    return backend


def write_together(folder, together, failures):
    """What each of the conversion's processes does with a model that several archives have."""
    sys.path.insert(0, str(ENGINE / 'Tools/3ds'))
    from data_twilight_steps import shared
    for n in range(100):
        together.wait()
        try:
            shared(Path(folder) / f'{n}.dna', bytes([n]) * 200_000)
        except Exception as error:
            failures.put(repr(error))
    failures.put(None)


def run(backend, source, output, work):
    done = subprocess.run([sys.executable, '-IB', backend / 'cartridge.py', 'zeldatp', source, output, '--progress-json'],
                          env={**os.environ, 'FORGE_WORK': str(work)}, capture_output=True, text=True)
    return done, [json.loads(line) for line in done.stdout.splitlines()]


class Engine(unittest.TestCase):
    def test_every_file_matches_its_sum(self):
        listed = dict(reversed(line.split('  ', 1)) for line in (ENGINE / 'SOURCES.txt').read_text().splitlines()
                      if len(line) > 66 and line[64:66] == '  ')
        there = {path.relative_to(ENGINE).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest() for path in ENGINE.rglob('*')
                 if path.is_file() and path.name != 'SOURCES.txt' and '__pycache__' not in path.parts}
        self.assertEqual(there, listed)

    def test_every_target_has_every_program(self):
        targets = json.loads((HERE / 'dependencies.json').read_text())
        programs = {folder.name: sorted(path.stem for path in folder.iterdir()) for folder in (ENGINE / 'programs').iterdir()}
        self.assertEqual(programs.keys(), targets.keys())
        self.assertEqual(len(set(map(tuple, programs.values()))), 1, programs)


class SharedFiles(unittest.TestCase):
    def test_processes_write_the_same_file_at_once(self):
        with tempfile.TemporaryDirectory() as folder:
            together, failures = multiprocessing.Barrier(6), multiprocessing.Queue()
            writers = [multiprocessing.Process(target=write_together, args=(folder, together, failures)) for _ in range(6)]
            for writer in writers:
                writer.start()
            found = []
            for _ in writers:
                while failure := failures.get(timeout=120):
                    found.append(failure)
            for writer in writers:
                writer.join()
            self.assertEqual(found, [])
            self.assertEqual({path.name: path.read_bytes() for path in Path(folder).iterdir()}, {f'{n}.dna': bytes([n]) * 200_000 for n in range(100)})


@unittest.skipUnless(TARGET, 'no package is for this computer')
class Conversion(unittest.TestCase):
    def test_summaries_between_the_events_are_no_error(self):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            tools = temp / 'zeldatp/Tools/3ds'
            tools.mkdir(parents=True)
            shutil.copy2(HERE / 'cartridge.py', temp)
            shutil.copy2(HERE / 'disc_tools.py', temp)
            (tools / 'data_twilight.py').write_text(
                'import sys\nfrom pathlib import Path\n'
                'print("3696 disc files, 2627 models", flush=True)\n'
                'print(\'{"event": "progress", "phase": "cartridge", "message": "Preparing pictures", "completed": 5, "total": 100}\')\n'
                'print()\nprint("  index 499296 bytes")\n'
                'Path(sys.argv[sys.argv.index("--output") + 1]).write_bytes(b"data")\n')
            output = temp / 'data.twilight'
            done = subprocess.run(
                [sys.executable, '-IB', '-c', 'import sys; from pathlib import Path; sys.path.insert(0, sys.argv[1]);'
                 'import cartridge; cartridge.twilight_princess("game.iso", Path(sys.argv[2]))', temp, output],
                env={**os.environ, 'FORGE_WORK': str(temp / 'work')}, capture_output=True, text=True)
            self.assertEqual((done.returncode, output.read_bytes()), (0, b'data'), done.stderr)
            self.assertEqual([json.loads(line)['completed'] for line in done.stdout.splitlines()], [5])

    def test_a_made_up_disc_is_converted(self):
        # In a folder with a space and letters of other alphabets, as people have them.
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp).resolve() / 'juegos ñ ゼルダ'
            temp.mkdir()
            source, output = temp / 'my disc.iso', temp / 'data.twilight'
            source.write_bytes(gzip.decompress((HERE / 'test_data/made_disc.iso.gz').read_bytes()))
            done, events = run(backend_in(temp), source, output, temp / 'work')
            log = temp / 'work/conversion.log'
            self.assertEqual(done.returncode, 0, done.stdout + done.stderr + (log.read_text(encoding='utf-8') if log.exists() else ''))
            data = output.read_bytes()
            self.assertEqual(data[:8], b'DUSKDATA')
            self.assertEqual((events[-1]['event'], events[-1]['bytes']), ('complete', len(data)))
            progress = [event['completed'] for event in events[:-1] if event['event'] == 'progress']
            self.assertEqual(progress, sorted(progress))
            self.assertFalse((temp / 'work').exists())

    def convert(self, contents, name='game.iso'):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            source, output = temp / name, temp / 'data.twilight'
            source.write_bytes(contents)
            done, events = run(backend_in(temp), source, output, temp / 'work folder')
            self.assertFalse(output.exists())
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertEqual([event['event'] for event in events].count('error'), 1)
            return events[-1]['message']

    def test_what_is_wrong_with_a_disc_is_said(self):
        header = bytearray(0x440)
        self.assertIn('is not the image of a GameCube disc', self.convert(bytes(header)))
        header[0x1c:0x20] = bytes.fromhex('c2339f3d')
        header[:6], header[0x20:0x2a] = b'GWMP8P', b'Other game'
        self.assertIn('is another disc, Other game (GWMP8P)', self.convert(bytes(header)))
        header[:8] = b'GZ2P01\0\1'
        self.assertIn('is revision 1 of the game', self.convert(bytes(header)))

    def test_an_rvz_of_another_game_is_refused(self):
        header = bytearray(0x78)
        header[:4], header[0x58:0x5e] = b'RVZ\x01', b'GWMP8P'
        self.assertIn('GZ2E01 or GZ2P01', self.convert(bytes(header), 'game.rvz'))


if __name__ == '__main__':
    unittest.main()
