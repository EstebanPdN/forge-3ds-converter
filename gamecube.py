"""Expose a raw GameCube disc to either packer for one conversion."""
from contextlib import contextmanager
from pathlib import Path
import os
import shutil
import subprocess
import tempfile

from twilight_pack import identity, require

DISC_IDS = {'dusklight': (b'GZ2E01', b'GZ2P01'), 'worms': (b'GWMP8P',)}


@contextmanager
def gamecube_iso(port, source, report):
    with source.open('rb') as disc:
        before = identity(disc)
        header = disc.read(0x78)
        if header[:4] != b'RVZ\x01':
            yield source
            return
        require(len(header) == 0x78, 'Truncated RVZ header.')
        require(header[0x58:0x5e] in DISC_IDS[port] and header[0x5e:0x60] == bytes(2),
                'Choose a revision 0 GameCube disc for this port: ' +
                ' or '.join(code.decode() for code in DISC_IDS[port]))
        size = int.from_bytes(header[0x24:0x2c], 'big')
        require(0x440 <= size <= 1459978240, 'Invalid GameCube RVZ disc size.')
        require(int.from_bytes(header[0x2c:0x34], 'big') == before[2], 'Incomplete RVZ file.')
        helper = Path(__file__).with_name('nodtool.exe' if os.name == 'nt' else 'nodtool')
        with tempfile.TemporaryDirectory(prefix='forge-rvz-') as temp:
            require(shutil.disk_usage(temp).free >= size, 'Insufficient free space for the temporary ISO.')
            iso = Path(temp) / 'disc.iso'
            report('Expanding RVZ to a temporary ISO', 0)
            result = subprocess.run([helper, 'convert', source, iso], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            require(result.returncode == 0 and iso.is_file() and iso.stat().st_size == size,
                    'RVZ conversion failed. Check the disc image and available temporary space.')
            require(identity(disc) == before and os.path.samestat(os.fstat(disc.fileno()), source.stat()),
                    'The input RVZ changed during conversion.')
            yield iso
