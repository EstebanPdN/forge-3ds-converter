#!/usr/bin/env python3
"""Every save of the betas and of v1.0 becomes one that the game accepts with either disc. The saves are made up here."""
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest

import twilight_save as save

SCRIPT = Path(save.__file__)


def quest_log(name=b'', hearts=15):
    log = bytearray(save.LOG)
    log[:4] = struct.pack('>HH', hearts, 12)
    log[0x58:0x5f] = b'F_SP108'
    log[save.PLAYER:save.PLAYER + len(name)] = name
    log[0x400:0x500] = bytes(range(256))
    log[-8:] = save.checksum(log)
    return bytes(log)


def card(*logs):
    start = b'\1' * 0x2400 + b'Zelda: Twilight Princess'
    return start.ljust(0x4000, b'\0') + save.sector(logs) * 2


def beta(data, game=b'GZ2E'):
    stat = save.NAME.ljust(32, b'\0') + struct.pack('<II', save.CARD, 0) + game + b'01' + b'\5\0'
    return b'DSVCARD1' + struct.pack('<I', 1) + stat.ljust(108, b'\0') + data


LINK = card(quest_log(b'Link'), quest_log(), quest_log(b'Zoe', 40))


class Convert(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name).resolve()

    def put(self, name, data):
        path = self.folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def saves(self, folder):
        found = {}
        for edition, game in save.EDITIONS.items():
            data = (folder / edition / 'Card A' / f'01-{game.decode()}-gczelda2.gci').read_bytes()
            self.assertEqual(len(data), 0x8040)
            self.assertEqual(data[:40], game + b'01\xff\x05' + b'gczelda2'.ljust(32, b'\0'))
            self.assertEqual(data[44:64].hex(), '000000000155015504000005' '0004ffff00002400')
            found[edition] = data[64:]
        self.assertEqual(found['USA'], found['EUR'])
        return found['USA']

    def test_a_beta_save_beside_the_game_goes_to_both_editions(self):
        for name in ('native-card0.bin', 'old_native-card0.bin', 'native-card0.GZ2E.backup'):
            with self.subTest(name):
                source = self.put('SD/3ds/DuskLight/saves/' + name, beta(LINK))
                written, on_card, kept, players, repaired, lost = save.convert(source)
                self.assertEqual((on_card, players, repaired, lost), (True, ['Link', 'Zoe'], [], []))
                self.assertEqual(self.saves(self.folder / 'SD/3ds/zeldatp'), LINK)
                self.assertFalse(kept)
                self.assertEqual(source.read_bytes(), beta(LINK))

    def test_a_save_in_another_folder_goes_beside_it(self):
        source = self.put('Downloads/01-GZ2P-gczelda2.gci', save.gci('EUR', LINK, 5))
        for name in ('Twilight Princess 3D save', 'Twilight Princess 3D save 2'):
            _, on_card, *_ = save.convert(source)
            self.assertFalse(on_card)
            self.assertEqual(self.saves(source.parent / name), LINK)

    def test_the_save_that_was_there_is_kept(self):
        source = self.put('3ds/DuskLight/saves/native-card0.bin', beta(LINK))
        started = save.gci('EUR', card(quest_log(b'New'), quest_log(), quest_log()), 9)
        there = self.put('3ds/zeldatp/EUR/Card A/01-GZ2P-gczelda2.gci', started)
        for old in ('old_', 'old_2_'):
            self.assertTrue(save.convert(source)[2])
            self.assertEqual(self.saves(self.folder / '3ds/zeldatp'), LINK)
            self.assertEqual((there.parent / (old + there.name)).read_bytes(), started)
            there.write_bytes(started)

    def test_a_save_under_the_name_of_the_other_edition(self):
        """What a player gets who copies it by hand: the game refuses it."""
        there = self.put('3ds/zeldatp/EUR/Card A/01-GZ2P-gczelda2.gci', save.gci('USA', LINK, 9))
        self.assertTrue(save.convert(there)[2])
        self.assertEqual(self.saves(self.folder / '3ds/zeldatp'), LINK)

    def test_a_damaged_log_comes_from_the_other_copy(self):
        data = bytearray(LINK)
        data[0x4008 + 0x450] ^= 1
        data[0x6008 + 2 * save.LOG + 0x450] ^= 1
        source = self.put('3ds/DuskLight/saves/native-card0.bin', beta(bytes(data)))
        self.assertEqual(save.convert(source)[3:], (['Link', 'Zoe'], [], []))
        self.assertEqual(self.saves(self.folder / '3ds/zeldatp'), LINK)

    def test_a_log_that_the_game_calls_corrupted(self):
        data = bytearray(LINK)
        for copy in save.COPIES:
            data[copy + 8 + 0x450] ^= 1             # still a game: its checksum is made again
            start = copy + 8 + 2 * save.LOG
            data[start:start + 0x300] = b'\xaa' * 0x300  # nothing to save
        source = self.put('3ds/DuskLight/saves/native-card0.bin', beta(bytes(data)))
        self.assertEqual(save.convert(source)[3:], (['Link'], [1], [3]))
        first = self.saves(self.folder / '3ds/zeldatp')[0x4008:][:save.LOG]
        self.assertEqual(first[-8:], save.checksum(first))
        self.assertEqual(first[:-8], bytes(data[0x4008:0x4008 + save.LOG - 8]))

    def test_a_save_that_was_cut_short(self):
        source = self.put('native-card0.pending', (b'DSVCARD0' + beta(LINK)[8:])[:120 + 0x6000])
        self.assertEqual(save.convert(source)[3], ['Link', 'Zoe'])

    def test_what_is_no_save(self):
        for data, reason in ((b'', 'not a Twilight Princess save'), (bytes(0x8040), 'not a Twilight Princess save'),
                             (beta(card(*[quest_log()] * 3)), 'no quest log in use'),
                             (beta(bytes(0x4000) + b'\xaa' * 0x4000), 'damaged')):
            source = self.put('native-card0.bin', data)
            done = subprocess.run([sys.executable, '-IB', SCRIPT, source, '--progress-json'], capture_output=True, text=True)
            self.assertEqual(done.returncode, 1)
            self.assertIn(reason, json.loads(done.stdout)['message'])
            self.assertEqual([path.name for path in self.folder.iterdir()], ['native-card0.bin'])

    def test_what_the_app_reads(self):
        source = self.put('native-card0.bin', beta(LINK))
        done = subprocess.run([sys.executable, '-IB', SCRIPT, source, '--progress-json'], capture_output=True, text=True, check=True)
        event = json.loads(done.stdout)
        self.assertEqual((event['event'], event['on_card'], event['players']), ('complete', False, ['Link', 'Zoe']))
        self.assertTrue(Path(event['output']).is_dir())


if __name__ == '__main__':
    unittest.main()
