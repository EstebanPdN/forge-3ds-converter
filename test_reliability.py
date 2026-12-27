"""Regression tests for desktop resource limits and failed conversions, without game data."""
import hashlib
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from unittest.mock import patch

import cartridge
import gamecube
from test_zeldatp import ENGINE, backend_in, run, TARGET

sys.path.insert(0, str(ENGINE / 'Tools/3ds'))
import compile_native_assets as assets
import forge_limits as limits
import list_stage_spawns as disc
import data_twilight as engine


class Budget(unittest.TestCase):
    def test_budget_and_reserve(self):
        for mode, workers in [('low', 1), ('balanced', 4), ('automatic', 8), ('fast', 16)]:
            budget = limits.Budget(mode, 64)
            self.assertEqual(budget.look(free=64000), workers)
            self.assertEqual(budget.threads, workers)
            self.assertEqual(budget.look(free=700), 1)
            self.assertTrue(budget.notice())
            self.assertEqual(budget.room(), 32)
            self.assertEqual(budget.look(busy=4, free=400), 1)
        self.assertEqual(limits.Budget('automatic', 2).look(free=64000), 1)
        with patch.object(limits, 'available_memory', return_value=None):
            budget = limits.Budget('automatic', 8)
            self.assertEqual(budget.look(), 2)
            self.assertIn('unknown', budget.notice())
            self.assertTrue(budget.fewer())
            self.assertEqual(budget.look(free=64000), 1)

    def test_mac_under_rosetta_uses_the_page_size_from_vm_stat(self):
        stats = 'Mach Virtual Memory Statistics: (page size of 16384 bytes)\nPages free: 65536.\nFile-backed pages: 131072.\n'
        with patch.object(sys, 'platform', 'darwin'), patch.object(subprocess, 'check_output', return_value=stats):
            self.assertEqual(limits.available_memory(), 3072)

    def test_linux_uses_available_memory_and_parent_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            proc = Path(folder)
            (proc / 'self').mkdir()
            (proc / 'meminfo').write_text('MemTotal: 16384000 kB\nMemAvailable: 4194304 kB\n')
            root = proc / 'control'
            self.assertEqual(limits.linux_available(proc, root), 4096)
            (proc / 'self/cgroup').write_text('0::/slice/app\n')
            group = root / 'slice'
            (group / 'app').mkdir(parents=True)
            (group / 'memory.max').write_text('max')
            (group / 'memory.high').write_text(str(3000 * limits.MIB))
            (group / 'memory.current').write_text(str(2000 * limits.MIB))
            (group / 'memory.stat').write_text(f'inactive_file {500 * limits.MIB}\nshmem {100 * limits.MIB}')
            self.assertEqual(limits.linux_available(proc, root), 1400)

    def test_low_memory_stops_before_starting_a_process(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(engine.Progress, 'app', True), \
                patch.object(limits, 'available_memory', return_value=300):
            receipts = engine.Receipts(Path(folder), None, limits.Budget('automatic', 6), {})
            with patch.object(receipts, 'process') as launch, self.assertRaisesRegex(SystemExit, 'Low available memory'):
                receipts.run('detail levels', {'a': ('levels', 'a', {})})
            launch.assert_not_called()

    def test_stop_request_preserves_completed_work(self):
        with tempfile.TemporaryDirectory() as folder, patch.object(engine.Progress, 'app', True):
            work = Path(folder)
            receipts = engine.Receipts(work, None, limits.Budget('automatic', 4), {})
            saved = work / 'banks/keep.dna'
            saved.write_bytes(b'keep')
            (work / 'stop.request').touch()
            with patch.object(receipts, 'process') as launch, self.assertRaisesRegex(SystemExit, 'Conversion paused'):
                receipts.run('detail levels', {'a': ('levels', 'a', {})})
            launch.assert_not_called()
            self.assertEqual(saved.read_bytes(), b'keep')

    def test_too_large_archive_is_refused_before_expansion(self):
        with self.assertRaisesRegex(ValueError, 'expanded size'):
            disc.yaz0(b'Yaz0' + struct.pack('>I', 2 ** 31))

    def test_rvz_on_linux_avoids_system_tmp(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'disc.rvz'
            head = bytearray(0x78)
            head[0:4] = b'RVZ\x01'
            head[0x58:0x5e] = b'GZ2P01'
            struct.pack_into('>QQ', head, 0x24, 0x440, len(head))
            source.write_bytes(head)
            home = Path(folder) / 'app data'
            def expand(args, **kwargs):
                args[-1].write_bytes(bytes(0x440))
                return subprocess.CompletedProcess(args, 0)
            with patch.object(sys, 'platform', 'linux'), patch.dict(os.environ, FORGE_WORK=str(home / 'zeldatp')), \
                    patch.object(subprocess, 'run', side_effect=expand):
                with gamecube.gamecube_iso('zeldatp', source, lambda *a: None) as iso:
                    self.assertEqual(iso.parent.parent.resolve(), home.resolve())
                self.assertFalse(iso.exists())


class ModelChecks(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = b'J3D2bmd3' + struct.pack('>I', 32) + bytes(20)
        payload = bytearray(128)
        payload[:8] = b'DUSKNA01'
        struct.pack_into('<I', payload, 12, len(payload))
        payload[24:56] = hashlib.sha256(self.source).digest()
        struct.pack_into('<I', payload, 124, zlib.crc32(payload[:124]))
        self.digest = hashlib.sha256(payload).hexdigest()
        self.bank = Path(folder.name) / 'file.dna'
        self.bank.write_bytes(payload)

    def inspect(self):
        assets.inspect(Path('inspect'), self.source, self.bank, [], {'parts': 1}, self.digest)

    def test_read_retry_uses_a_fresh_copy_and_checks_proof(self):
        calls = []
        def native(cmd, cwd, **kwargs):
            calls.append(cwd)
            self.assertEqual((cwd / cmd[1]).read_bytes(), self.source)
            self.assertEqual((cwd / cmd[2]).read_bytes(), self.bank.read_bytes())
            if len(calls) == 1:
                return subprocess.CompletedProcess(cmd, 3)
            self.assertEqual(cmd[2], self.bank.name)
            return subprocess.CompletedProcess(cmd, 0, '{"parts": 2}')
        with patch.object(subprocess, 'run', side_effect=native), patch.object(assets.time, 'sleep'):
            with self.assertRaisesRegex(ValueError, 'disagrees'):
                self.inspect()
        self.assertEqual(len(set(calls)), 2)

    def test_repeat_rejection_never_publishes(self):
        with patch.object(subprocess, 'run', return_value=subprocess.CompletedProcess([], 3)) as native, patch.object(assets.time, 'sleep'):
            with self.assertRaisesRegex(ValueError, '3 attempts'):
                self.inspect()
            self.assertEqual(native.call_count, 3)

    def test_damaged_cache_is_rejected(self):
        self.bank.write_bytes(b'partial')
        with self.assertRaisesRegex(ValueError, 'conversion report'):
            self.inspect()


class ImageIntegrity(unittest.TestCase):
    def test_corruption_identifies_the_image(self):
        from native_texture_pack import compile_images
        packed = compile_images([dict(id=7, width=8, height=8, format='l8', levels=[bytes(64)])])
        with self.assertRaisesRegex(assets.ImageIntegrityError, 'Native image payload CRC, image 7'):
            assets.images_from_pack(packed[:-1] + b'X')

    def test_retry_does_not_turn_texture_damage_into_an_unsupported_model(self):
        with patch.object(assets, 'read_fst', return_value={}):
            archives = assets.Archives(None)
        dependencies = patch.object(assets, 'dependencies_for', return_value=[])
        dependencies.start()
        self.addCleanup(dependencies.stop)
        error = assets.ImageIntegrityError('Native image payload CRC')
        good = {'status': 'validated'}
        with patch.object(assets, 'build_model', side_effect=[error, good]) as build:
            self.assertIs(archives.convert(b'J3D2bmd2' + struct.pack('>I', 32) + bytes(20), {}, None, None, ()), good)
            self.assertEqual(build.call_count, 2)
        with patch.object(assets, 'build_model', side_effect=error) as build:
            with self.assertRaisesRegex(RuntimeError, 'failed twice'):
                archives.convert(b'J3D2bmd3' + struct.pack('>I', 32) + bytes(20), {}, None, None, ())
            self.assertEqual(build.call_count, 2)
        self.assertEqual(list(archives.done.values()), [good])

    @unittest.skipUnless(TARGET, 'no package for this system')
    def test_resume_rebuilds_bad_output_and_legacy_crc_omission(self):
        # Use the real native reader and two independent failures in the artificial disc.
        import gzip
        import json
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            source, work = root / 'game.iso', root / 'work'
            source.write_bytes(gzip.decompress((ENGINE.parents[1] / 'test_data/made_disc.iso.gz').read_bytes()))
            backend = backend_in(root) / 'zeldatp'
            def convert(output):
                result = subprocess.run([sys.executable, '-IB', '-X', 'utf8', backend / 'Tools/3ds/data_twilight.py',
                                         '--iso', source, '--work', work, '--tools', backend / 'programs',
                                         '--output', output, '--jobs', '2', '--progress-json'],
                                        capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=180)
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                return result.stderr

            original, recovered = root / 'original', root / 'recovered'
            convert(original)
            missing = work / 'receipts/archive~res~Object~Field.arc.json'
            entry = json.loads(missing.read_text())
            row, = entry['result']
            entry['result'] = [dict(archive=row['archive'], model=row['model'], source_sha256=row['source_sha256'],
                                    status='unsupported', reason='Native image payload CRC')]
            entry['wrote'] = {}
            missing.write_text(json.dumps(entry))

            # A damaged bank recorded as written by the previous conversion.
            # Its receipt matches the bytes on disk, so the native read must catch it.
            bad = work / 'receipts/archive~res~Object~Face.arc.json'
            entry = json.loads(bad.read_text())
            name, = entry['wrote']
            bank = work / name.removeprefix('work:')
            clean = bank.read_bytes()
            damaged = clean[:-1] + bytes([clean[-1] ^ 1])
            bank.write_bytes(damaged)
            entry['result'][0]['native_sha256'] = entry['wrote'][name] = hashlib.sha256(damaged).hexdigest()
            bad.write_text(json.dumps(entry))
            log = convert(recovered)
            self.assertIn('Rebuilding', log)
            self.assertIn('Face.arc/face.bmd', log)
            self.assertIn('bank_key', json.loads(missing.read_text())['result'][0])
            self.assertEqual(clean, bank.read_bytes())
            self.assertEqual(original.read_bytes(), recovered.read_bytes())


class Output(unittest.TestCase):
    def test_an_output_created_during_conversion_is_preserved(self):
        with tempfile.TemporaryDirectory() as folder:
            work = Path(folder) / 'work'
            output = Path(folder) / 'data.twilight'
            def other_writer(engine, work, iso, staging, errors):
                staging.write_bytes(b'new')
                output.write_bytes(b'keep')
            with patch.dict(os.environ, FORGE_WORK=str(work)), patch.object(cartridge, 'run_engine', other_writer):
                with self.assertRaises(FileExistsError):
                    cartridge.twilight_princess('fake.iso', output)
            self.assertEqual(output.read_bytes(), b'keep')

    @unittest.skipUnless(TARGET, 'no package for this system')
    def test_error_has_a_log_and_the_previous_one_is_kept(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            work = root / 'work'
            work.mkdir()
            (work / 'conversion.log').write_text('first')
            source = root / 'test.iso'
            source.write_bytes(bytes(0x440))
            done, events = run(backend_in(root), source, root / 'data.twilight', work)
            self.assertEqual(done.returncode, 1)
            self.assertTrue(events[-1]['hasLog'])
            self.assertEqual((work / 'conversion.previous.log').read_text(), 'first')
            self.assertIn(events[-1]['message'], (work / 'conversion.log').read_text(encoding='utf-8'))
