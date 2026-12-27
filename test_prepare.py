"""Converter contracts for Minish Cap, Wind Waker and the shared Twilight library."""
from pathlib import Path
import json
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

import cartridge
from prepare import check_waker
from test_zeldatp import ENGINE, HERE, TARGET


class Prepare(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_direct_rom_is_not_converted(self):
        source = self.root / 'game.gba'
        source.write_bytes(b'original')
        output = self.root / 'minish.gba'
        with self.assertRaisesRegex(ValueError, 'Unknown game'):
            cartridge.convert('minish', source, output)
        self.assertFalse(output.exists())
        self.assertEqual(source.read_bytes(), b'original')

    def test_waker_rejects_wrong_region_and_broken_table(self):
        source = self.root / 'game.iso'
        image = self.root / 'data.waker'
        for code in (b'GZLJ01', b'GZLE01', b'GZLP01'):
            header = bytearray(0x800)
            header[:6] = code
            header[0x1c:0x20] = bytes.fromhex('c2339f3d')
            source.write_bytes(header)
            with self.assertRaises(ValueError):
                cartridge.convert('windwaker', source, image)
            self.assertFalse(image.exists())
        image.write_bytes(bytes(64))
        with source.open('rb') as stream, self.assertRaisesRegex(ValueError, 'Incomplete'):
            check_waker(stream, b'GZLP01\0\0', [], image)

    def test_memory_is_automatic_even_with_an_old_setting(self):
        import gamecube
        import os
        gamecube.automatic_budget(2)
        with patch.dict(os.environ, FORGE_MEMORY='fast'), patch.object(os, 'cpu_count', return_value=12):
            with patch('forge_limits.available_memory', return_value=680):
                limited = gamecube.automatic_budget(8)
                self.assertEqual(limited.now, 1)
                self.assertIn('longer', limited.notice())
            with patch('forge_limits.available_memory', return_value=16000):
                self.assertEqual(gamecube.automatic_budget(8).now, 8)
                self.assertEqual(gamecube.automatic_budget(2).now, 2)

    def test_all_five_ports_and_packer_targets(self):
        ports = json.loads((HERE / 'ports.json').read_text())
        self.assertEqual(set(ports), {'zeldatp','mk64','worms','sm64ds','windwaker'})
        self.assertEqual(ports['windwaker']['sd'] + ports['windwaker']['output'], '/3ds/WindWaker/data.waker')
        for game in ('zeldatp', 'windwaker'):
            self.assertTrue(ports[game]['support'].startswith('GameCube only.'))
            self.assertEqual(ports[game]['extensions'], ['iso', 'rvz'])
        for target in json.loads((HERE / 'dependencies.json').read_text()):
            packer = 'wwconvert.exe' if target == 'windows-x64' else 'wwconvert'
            self.assertTrue((HERE / 'engines/windwaker' / target / packer).is_file())

    @unittest.skipUnless(TARGET, 'no helper for this system')
    def test_native_calls_and_unrecognized_model_fallback(self):
        sys.path.insert(0, str(ENGINE / 'Tools/3ds'))
        self.addCleanup(sys.path.pop, 0)
        import forge_core
        self.addCleanup(forge_core.use, None)
        forge_core.load(ENGINE / 'programs' / TARGET)
        self.assertTrue(forge_core.ready())
        self.assertTrue(forge_core.known(zlib.decompress((ENGINE/'Tools/3ds/known_levels.zlib').read_bytes())))
        self.assertEqual(forge_core.ready_model('00'*32, b'', b'wrong')[0], forge_core.UNKNOWN)
        stream = b'Yaz0' + struct.pack('>I',3) + bytes(8) + b'\xe0abc'
        self.assertEqual(forge_core.yaz0(stream), b'abc')
