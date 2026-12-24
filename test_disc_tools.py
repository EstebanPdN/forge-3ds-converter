#!/usr/bin/env python3
"""The shared disc reader on a synthetic disc, and publication without replacing; no game data."""
import io
from pathlib import Path
import struct
import tempfile
import unittest

import disc_tools


def disc(game):
    raw = bytearray(0x3000)
    raw[:8] = game
    for offset, value in ((0x1c, 0xc2339f3d), (0x420, 0x500), (0x424, 0x1000),
                          (0x428, 64), (0x500, 256), (0x590, 16)):
        struct.pack_into('>I', raw, offset, value)
    struct.pack_into('>III', raw, 0x1000, 0x01000000, 0, 2)
    struct.pack_into('>III', raw, 0x100c, 0, 0x2000, 4)
    raw[0x1018:0x101e] = b'A.bin\0'
    raw[0x2000:0x2004] = b'DATA'
    return raw


class DiscTools(unittest.TestCase):
    def test_worms_beta_accepts_only_europe_and_preserves_the_dol_extent(self):
        europe = b'GWMP8P\0\0'
        for game in (europe, b'GWME8P\0\0', b'GZ2P01\0\0', b'GWMP8P\0\1'):
            raw = disc(game)
            stream = io.BytesIO(raw)
            def read_layout():
                return disc_tools.disc_layout(lambda off, n: disc_tools.exact(stream, off, n),
                                        len(raw), (europe,), 'European Worms ISO required')
            with self.subTest(game=game):
                if game != europe:
                    with self.assertRaisesRegex(ValueError, 'European Worms'):
                        read_layout()
                else:
                    _, files, dol = read_layout()
                    self.assertEqual(dol, (0x500, 272))
                    self.assertEqual(files, [(1, b'/A.bin', 0x2000, 4)])

    def test_publish_never_replaces_a_file(self):
        with tempfile.TemporaryDirectory() as temp:
            staged, output = Path(temp) / 'staged', Path(temp) / 'output'
            staged.write_bytes(b'new')
            disc_tools.publish(staged, output)
            self.assertEqual((staged.exists(), output.read_bytes()), (False, b'new'))
            staged.write_bytes(b'newer')
            with self.assertRaises(OSError):
                disc_tools.publish(staged, output)
            self.assertEqual((staged.read_bytes(), output.read_bytes()), (b'newer', b'new'))


if __name__ == '__main__':
    unittest.main()
