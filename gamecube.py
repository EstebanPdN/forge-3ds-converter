"""Expose a raw GameCube disc to either packer for one conversion."""
from contextlib import contextmanager
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import sys

from disc_tools import identity, require

DISC_IDS = {'zeldatp': (b'GZ2E01', b'GZ2P01'), 'worms': (b'GWMP8P',), 'windwaker': (b'GZLE01', b'GZLP01')}


def automatic_budget(maximum):
    # This module lives beside zeldatp in the app and beside engines in a checkout.
    root = Path(__file__).resolve().parent
    home = root if (root / 'zeldatp').is_dir() else root / 'engines'
    tools = str(home / 'zeldatp/Tools/3ds')
    if tools not in sys.path:
        sys.path.insert(0, tools)
    from forge_limits import Budget
    budget = Budget('automatic', os.cpu_count() or 1, maximum)
    budget.look()
    return budget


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
        # Linux /tmp often lives in RAM. Keep the expanded disc on the
        # application data volume for the duration of a long conversion.
        folder = None
        if sys.platform.startswith('linux'):
            folder = Path(os.environ['FORGE_WORK']).parent if 'FORGE_WORK' in os.environ else source.parent
            folder.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='forge-rvz-', dir=folder) as temp:
            require(shutil.disk_usage(temp).free >= size, 'Insufficient free space for the temporary ISO.')
            iso = Path(temp) / 'disc.iso'
            report('Expanding RVZ to a temporary ISO', 0)
            budget = automatic_budget(2)
            if budget.short:
                from disc_tools import emit
                emit('memory', 'memory', message=budget.notice(), workers=budget.now)
            result = subprocess.run([helper, 'convert', source, iso], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                    env={**os.environ, 'RAYON_NUM_THREADS': str(budget.now)})
            require(result.returncode == 0 and iso.is_file() and iso.stat().st_size == size,
                    'RVZ conversion failed. Check the disc image and available temporary space.')
            require(identity(disc) == before and os.path.samestat(os.fstat(disc.fileno()), source.stat()),
                    'The input RVZ changed during conversion.')
            if budget.short:
                emit('memory', 'memory', message='')
            yield iso
