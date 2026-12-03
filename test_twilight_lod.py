#!/usr/bin/env python3
"""zelda.lod step on a synthetic disc: the WebAssembly tools run, a refused store is
never published and never costs zelda.twilight. No game data."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

import twilight_lod
from test_twilight_pack import disc

HERE = Path(__file__).resolve().parent
NODE = shutil.which('node')


def built():
    try:
        return all(twilight_lod.component(name) for name in ('model_lod_build.wasm', 'model_lod_check.wasm'))
    except ValueError:
        return False


class Pins(unittest.TestCase):
    def test_sincos_table_matches_its_pin(self):
        pins = json.loads((HERE / 'model_lod/pins.json').read_text())
        table = (HERE / 'model_lod/apple_arm64_sincos.bin').read_bytes()
        self.assertEqual(len(table), 32769 * 16)
        self.assertEqual(hashlib.sha256(table).hexdigest(), pins['apple_arm64_sincos.bin'])


@unittest.skipUnless(NODE and built(), 'needs node and python3 model_lod/build_wasm.py')
class Backend(unittest.TestCase):
    def convert(self, root, env):
        source = root / 'disc.iso'
        source.write_bytes(disc())
        result = subprocess.run([sys.executable, '-I', str(HERE / 'cartridge.py'), 'dusklight', str(source),
                                 str(root / 'zelda.twilight'), '--progress-json'],
                                capture_output=True, text=True, env={**os.environ, **env})
        events = [json.loads(line) for line in result.stdout.splitlines() if line.startswith('{')]
        return result.returncode, events

    def test_builder_runs_and_a_refused_store_keeps_zelda_twilight(self):
        # A disc without models gives a store of no records, which the game's
        # reader refuses: the converter must not publish it, and must still
        # finish zelda.twilight.
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            code, events = self.convert(root, {'FORGE_NODE': NODE})
            self.assertEqual(code, 0, events)
            complete = events[-1]
            self.assertEqual(complete['event'], 'complete')
            self.assertEqual(complete['output'], str(root / 'zelda.twilight'))
            self.assertIsNone(complete['lod'])
            self.assertIn('malformed', complete['lod_error'])
            self.assertTrue(any(e['phase'] == 'lod' and e['completed'] == e['total'] for e in events))
            self.assertEqual(sorted(p.name for p in root.iterdir()), ['disc.iso', 'zelda.twilight'])

    def test_missing_runtime_is_reported_not_fatal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            code, events = self.convert(root, {'FORGE_NODE': str(root / 'no-node')})
            self.assertEqual(code, 0, events)
            self.assertIn('JavaScript runtime', events[-1]['lod_error'])
            self.assertTrue((root / 'zelda.twilight').is_file())

    def test_existing_zelda_lod_stops_before_any_work(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'zelda.lod').write_bytes(b'mine')
            code, events = self.convert(root, {'FORGE_NODE': NODE})
            self.assertEqual(code, 1)
            self.assertIn('already exists: zelda.lod', events[-1]['message'])
            self.assertFalse((root / 'zelda.twilight').exists())
            self.assertEqual((root / 'zelda.lod').read_bytes(), b'mine')

    def test_runner_reports_the_builder_summary(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.convert(root, {'FORGE_NODE': str(root / 'no-node')})
            work = root / 'work'
            work.mkdir()
            result = subprocess.run([NODE, str(twilight_lod.component('lod_runner.cjs')), 'build',
                                     str(twilight_lod.component('model_lod_build.wasm')), str(root / 'zelda.twilight'),
                                     str(work)], capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            summary = json.loads(result.stdout.splitlines()[-1])
            self.assertEqual((summary['event'], summary['files'], summary['records']), ('complete', 0, 0))  # model files, records
            self.assertEqual((work / 'zelda.lod').stat().st_size, summary['bytes'])


if __name__ == '__main__':
    unittest.main()
