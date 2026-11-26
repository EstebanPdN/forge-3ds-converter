from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from gamecube import gamecube_iso


class GameCubeInput(unittest.TestCase):
    def test_iso_passes_through_and_rvz_signature_selects_decoder(self):
        with TemporaryDirectory() as temp:
            path = Path(temp) / 'example.iso'
            for port in ('dusklight', 'worms'):
                path.write_bytes(b'GZ2P01')
                with gamecube_iso(port, path, None) as iso:
                    self.assertEqual(iso, path)
                path.write_bytes(b'RVZ\x01')
                with self.assertRaisesRegex(ValueError, 'Truncated RVZ'):
                    with gamecube_iso(port, path, None):
                        self.fail('Truncated image reached packer')
