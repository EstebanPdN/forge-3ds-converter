"""Converter contracts for Minish Cap, Wind Waker and the shared Twilight library."""
from pathlib import Path
import hashlib
import json
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch
import zlib

import cartridge
from prepare import check_waker, MINISH
from test_zeldatp import ENGINE, HERE, TARGET


class Prepare(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def test_minish_bad_or_truncated_rom(self):
        source = self.root / 'game.gba'
        output = self.root / 'minish.gba'
        for size in (1024, 16 << 20):
            with source.open('wb') as f:
                f.truncate(size)
            with self.assertRaisesRegex(ValueError, 'Minish Cap'):
                cartridge.convert('minish', source, output)
            self.assertFalse(output.exists())

    def test_minish_preserves_original_and_existing_files(self):
        source = self.root / 'game.gba'
        output = self.root / 'minish.gba'
        with source.open('wb') as f:
            f.truncate(16 << 20)
        with source.open('rb') as rom:
            digest = hashlib.file_digest(rom, 'sha1').hexdigest()
        with patch.dict(MINISH, {digest:'USA'}), patch.object(cartridge, 'emit'):
            cartridge.convert('minish', source, output)
            cartridge.convert('minish', output, output)
            with output.open('rb') as copy:
                self.assertEqual(hashlib.file_digest(copy, 'sha1').hexdigest(), digest)
            output.write_bytes(b'keep')
            with self.assertRaises(FileExistsError):
                cartridge.convert('minish', source, output)
            self.assertEqual(output.read_bytes(), b'keep')

    def test_waker_rejects_wrong_region_and_broken_table(self):
        with patch.object(sys, "path", [str(ENGINE / "Tools/3ds"), *sys.path]):
            import forge_limits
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

    def test_all_six_ports_and_packer_targets(self):
        ports = json.loads((HERE / 'ports.json').read_text())
        self.assertEqual(set(ports), {'zeldatp','mk64','worms','sm64ds','windwaker','minish'})
        self.assertEqual(ports['windwaker']['sd'] + ports['windwaker']['output'], '/3ds/WindWaker/data.waker')
        self.assertEqual(ports['minish']['sd'], '/3ds/The Minish Cap 3DS/')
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
