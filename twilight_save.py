"""A save of Twilight Princess 3D that every version of the game accepts.

The betas kept it in native-card0.bin, a header of their own before the game's data. v1.0 takes that file
over by itself, but only for the same edition of the game: with the European disc it does not look at a save
made with the USA disc. The game's data is the same in both, so this writes the save under both names:

    USA/Card A/01-GZ2E-gczelda2.gci
    EUR/Card A/01-GZ2P-gczelda2.gci

Two copies of the three quest logs are in a save, each log with its checksum. A damaged log is taken from the
other copy; when both have a wrong checksum but still hold a game, the checksum is made again. The file that was chosen is never changed, and a save that is in the way is renamed, not deleted.
"""
import os
from pathlib import Path
import struct
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from disc_tools import emit

EDITIONS = {'USA': b'GZ2E', 'EUR': b'GZ2P'}
NAME = b'gczelda2'
BETA, GCI = 120, 64      # the headers before the game's data
CARD = 0x8000            # the game's data: banner and title, and two copies of the logs
COPIES, SECTOR = (0x4000, 0x6000), 0x2000
LOG, PLAYER = 0xA94, 0x1B4
NOT_A_SAVE = ('This is not a Twilight Princess save. Choose native-card0.bin, in 3ds/DuskLight/saves '
              'on your SD card, or a GCI file.')


def game_data(data):
    if data[:7] == b'DSVCARD' and data[12:21] == NAME + b'\0':
        card = data[BETA:]
    elif data[:3] == b'GZ2' and data[4:6] == b'01' and data[8:17] == NAME + b'\0':
        card = data[GCI:]
    else:
        raise ValueError(NOT_A_SAVE)
    return card[:CARD].ljust(CARD, b'\0')


def checksum(log):
    total = sum(log[:-8])
    return struct.pack('>II', total, -(total + len(log) - 8) & 0xffffffff)


def player(log):
    return log[PLAYER:PLAYER + 16].split(b'\0')[0]


def readable(log):
    """Whether a log whose checksum is wrong still holds a game: a name, a place and a number of hearts."""
    name, place = player(log), log[0x58:0x60].rstrip(b'\0')
    most, life = struct.unpack('>HH', log[:4])
    return bool(name) and min(name) >= 0x20 and place.isascii() and place.decode('ascii').isprintable() and bool(place) and \
        15 <= most <= 100 and life <= 80


def quest_logs(card):
    """The three logs, the players' names, and the numbers of the logs that were repaired and that were lost."""
    logs, players, repaired, lost = [], [], [], []
    for number in range(3):
        copies = [card[start:start + LOG] for start in (copy + 8 + number * LOG for copy in COPIES)]
        log = next((copy for copy in copies if copy[-8:] == checksum(copy)), None)
        if log is None:
            # The game calls this one corrupted and does not open it.
            log = next(filter(readable, copies), None)
            if log is not None:
                log = log[:-8] + checksum(log)
                repaired.append(number + 1)
            else:
                if any(map(any, copies)):
                    lost.append(number + 1)
                log = bytes(LOG)
        logs.append(log)
        if player(log):
            players.append(player(log).decode('latin-1'))
    if not players:
        raise ValueError('The quest logs of this save are damaged. Try another copy of it, such as '
                         'native-card0.GZ2E.backup.' if lost else 'This save has no quest log in use.')
    return logs, players, repaired, lost


def sector(logs):
    data = struct.pack('<II', 0, 6) + b''.join(logs)
    data = data.ljust(SECTOR - 4, b'\0')
    total = sum(struct.unpack(f'>{len(data) // 2}H', data))
    return data + struct.pack('<HH', -(total + len(data) // 2) & 0xffff, total & 0xffff)


def gci(edition, card, now):
    header = struct.pack('>4s2sBB32sIIHHBBHHHI', EDITIONS[edition], b'01', 0xff, 5, NAME, now, 0, 0x155, 0x155, 4, 0, 5,
                         CARD // 0x2000, 0xffff, 0x2400)
    return header + card


def destination(source):
    """zeldatp of the SD card that the save is on, or a new folder beside it."""
    for folder in source.parents:
        if folder.parent.name.lower() == '3ds' and folder.name.lower() in ('dusklight', 'zeldatp'):
            return folder.parent / 'zeldatp', True
    number = 1
    while True:
        folder = source.parent / ('Twilight Princess 3D save' + (f' {number}' if number > 1 else ''))
        if not folder.exists():
            return folder, False
        number += 1


def set_aside(path):
    number = 1
    while (to := path.with_name(('old_' if number == 1 else f'old_{number}_') + path.name)).exists():
        number += 1
    path.rename(to)


def convert(source):
    source = Path(source).resolve()
    with source.open('rb') as file:
        card = game_data(file.read(BETA + CARD))
    logs, *found = quest_logs(card)
    card = card[:COPIES[0]] + sector(logs) * 2
    folder, on_card = destination(source)
    written, kept = [], False
    now = max(0, int(time.time()) - 946684800)  # a card counts from 2000
    for edition, game in EDITIONS.items():
        path = folder / edition / 'Card A' / f'01-{game.decode()}-gczelda2.gci'
        data = gci(edition, card, now)
        path.parent.mkdir(parents=True, exist_ok=True)
        written.append(path)
        if path.exists():
            if path.read_bytes()[GCI:] == card and path.read_bytes()[:4] == game:
                continue
            set_aside(path)
            kept = True
        with path.open('xb') as file:
            file.write(data)
            file.flush()
            os.fsync(file.fileno())
        if path.read_bytes() != data:
            raise OSError('The converted save could not be read back. Check the SD card.')
    return written, on_card, kept, *found


if __name__ == '__main__':
    try:
        written, on_card, kept, players, repaired, lost = convert(sys.argv[1])
        emit('complete', 'complete', message='Save converted', output=str(written[0].parents[1]), on_card=on_card,
             kept=kept, players=players, repaired=repaired, lost=lost)
    except Exception as error:
        emit('error', 'error', message=str(error))
        sys.exit(1)
