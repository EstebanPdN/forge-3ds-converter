#!/usr/bin/env python3
"""Twilight Princess 3D: the vendored engine is whole, and what it says reaches the app. No game data."""
import hashlib
import json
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


class Engine(unittest.TestCase):
    def test_every_file_matches_its_sum(self):
        listed = dict(reversed(line.split('  ', 1)) for line in (ENGINE / 'SOURCES.txt').read_text().splitlines()
                      if len(line) > 66 and line[64:66] == '  ')
        there = {str(path.relative_to(ENGINE)): hashlib.sha256(path.read_bytes()).hexdigest() for path in ENGINE.rglob('*')
                 if path.is_file() and path.name != 'SOURCES.txt' and '__pycache__' not in path.parts}
        self.assertEqual(there, listed)

    def test_ports_name_only_known_targets(self):
        targets = json.loads((HERE / 'dependencies.json').read_text())
        for port in json.loads((HERE / 'ports.json').read_text()).values():
            self.assertLessEqual(set(port.get('only', targets)), set(targets))


@unittest.skipUnless(sys.platform == 'darwin' and platform.machine() == 'arm64', 'the programs are for Apple silicon')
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

    def convert(self, contents, name='game.iso'):
        with tempfile.TemporaryDirectory() as temp:
            temp = Path(temp)
            backend = temp / 'backend'
            backend.mkdir()
            for part in ('cartridge.py', 'gamecube.py', 'disc_tools.py'):
                shutil.copy2(HERE / part, backend)
            shutil.copytree(ENGINE, backend / 'zeldatp')
            source, output = temp / name, temp / 'data.twilight'
            source.write_bytes(contents)
            done = subprocess.run([sys.executable, '-IB', backend / 'cartridge.py', 'zeldatp', source, output, '--progress-json'],
                                  env={**os.environ, 'FORGE_WORK': str(temp / 'work folder')}, capture_output=True, text=True)
            self.assertFalse(output.exists())
            self.assertEqual(done.returncode, 1, done.stderr)
            events = [json.loads(line) for line in done.stdout.splitlines()]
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
