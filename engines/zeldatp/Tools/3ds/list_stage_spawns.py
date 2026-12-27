#!/usr/bin/env python3
"""List original player start points per stage room from the private disc.

Reads the owner's ISO read-only and saves only stage/room names, start point
numbers, positions, start modes and arrival-event numbers (with the raw
parameter word); no archive payload is written. Used to choose valid
boot-stage.txt entries for the multi-location Azahar test matrix and, through
generate_zone_table.py, the start points of the automatic test.
"""
import argparse
import json
from pathlib import Path
import re
import struct

import forge_core


def be32(data, at):
    return struct.unpack_from('>I', data, at)[0]


def read_fst(disc):
    disc.seek(0x424)
    offset, size = struct.unpack('>II', disc.read(8))
    disc.seek(offset)
    if not 12 <= size <= 16 << 20:
        raise ValueError('Invalid file table size')
    fst = disc.read(size)
    count = be32(fst, 8)
    if not 1 <= count <= min(65536, len(fst) // 12):
        raise ValueError('Invalid file count')
    names = fst[count * 12:]
    files = {}

    def walk(index, end, prefix):
        while index < end:
            flags = fst[index * 12]
            name_at = be32(fst, index * 12) & 0xffffff
            name = names[name_at:names.index(b'\0', name_at)].decode('ascii')
            # Paths and lines are made of them. The game refuses the same ones (Disc::validate).
            if not name.isprintable() or '/' in name or '\\' in name or name in ('', '.', '..') or len(name) > 255:
                raise ValueError('Damaged file table')
            if flags:
                following = be32(fst, index * 12 + 8)
                if not index < following <= end:
                    raise ValueError('Damaged file table')
                walk(index + 1, following, prefix + name + '/')
                index = following
            else:
                files[prefix + name] = (be32(fst, index * 12 + 4), be32(fst, index * 12 + 8))
                index += 1
    walk(1, count, '/')
    return files


def literal_runs(header):
    """What a group of Yaz0 is made of: the literals before each of its copies, and those after the last."""
    runs, literals = [], 0
    for bit in range(8):
        if header & 0x80 >> bit:
            literals += 1
        else:
            runs.append(literals)
            literals = 0
    return tuple(runs), literals


GROUPS = [literal_runs(header) for header in range(256)]


def yaz0(data):
    if data[:4] != b'Yaz0':
        return data
    size = be32(data, 4)
    if size > 64 << 20:
        raise ValueError('Archive exceeds the expanded size limit')
    made = forge_core.yaz0(data)
    if made is not None:
        return made
    out = bytearray()
    at = 16
    while len(out) < size:
        runs, literals = GROUPS[data[at]]
        at += 1
        for before in runs:
            if before and len(out) < size:
                out += data[at:at + before]
                at += before
                if len(out) >= size:
                    del out[size:]
            if len(out) >= size:
                break
            first, second = data[at], data[at + 1]
            count = first >> 4
            if count:
                count += 2
                at += 2
            else:
                count = data[at + 2] + 0x12
                at += 3
            start = len(out) - ((first & 15) << 8 | second) - 1
            if start < 0:
                raise IndexError('Damaged Yaz0 data')
            piece = out[start:start + count]
            out += piece if len(piece) == count else (piece * (count // len(piece) + 1))[:count]
        else:
            if literals and len(out) < size:
                out += data[at:at + literals]
                at += literals
                if len(out) > size:
                    del out[size:]
    return bytes(out)


def rarc_files(data):
    if data[:4] != b'RARC':
        raise ValueError('not a RARC archive')
    data_start = be32(data, 12) + 0x20
    entries, entry_count = be32(data, 0x2c) + 0x20, be32(data, 0x28)
    strings = be32(data, 0x34) + 0x20
    for i in range(entry_count):
        at = entries + i * 0x14
        flags = data[at + 4]
        name_at = struct.unpack_from('>H', data, at + 6)[0]
        name = data[strings + name_at:data.index(b'\0', strings + name_at)].decode('ascii', 'replace')
        if flags & 2 or name in ('.', '..'):
            continue
        start, size = be32(data, at + 8), be32(data, at + 12)
        yield name, data[data_start + start:data_start + start + size]


def player_points(dzr):
    points = []
    for i in range(be32(dzr, 0)):
        tag, count, offset = struct.unpack_from('>4sII', dzr, 4 + i * 12)
        if tag != b'PLYR':
            continue
        for n in range(count):
            at = offset + n * 32
            name = dzr[at:at + 8].split(b'\0')[0].decode('ascii', 'replace')
            x, y, z = struct.unpack_from('>fff', dzr, at + 12)
            angle_z = struct.unpack_from('>h', dzr, at + 28)[0]
            params = be32(dzr, at + 8)
            # Player start mode (bits 12-16 of the actor parameters): 2 starts on the horse.
            mode = (params >> 12) & 0x1f
            # Room map event started on arrival (top byte, 0xff = none): a
            # cutscene or a camera event whose exit can take Link elsewhere
            # (Alpha 6: the Fanadi vision exits of zones 35 and 74).
            event = params >> 24
            points.append({'point': angle_z & 0xff, 'mode': mode, 'event': event, 'params': f'{params:08x}',
                           'name': name, 'position': [round(x, 1), round(y, 1), round(z, 1)]})
    return points


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--private-disc', type=Path, required=True)
    parser.add_argument('--stages', required=True, help='Comma-separated stage names, e.g. F_SP121,D_MN05')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    result = {'origin': 'private disc metadata; start points only', 'stages': {}}
    with args.private_disc.open('rb') as disc:
        files = read_fst(disc)
        for stage in args.stages.split(','):
            rooms = {}
            for path, (offset, size) in sorted(files.items()):
                match = re.fullmatch(rf'/res/Stage/{re.escape(stage)}/R(\d+)_00\.arc', path)
                if not match:
                    continue
                disc.seek(offset)
                for name, payload in rarc_files(yaz0(disc.read(size))):
                    if name.endswith('.dzr'):
                        points = player_points(payload)
                        if points:
                            rooms[int(match[1])] = points
            result['stages'][stage] = rooms
    args.output.write_text(json.dumps(result, indent=1) + '\n')
    for stage, rooms in result['stages'].items():
        summary = {room: sorted({p['point'] for p in points}) for room, points in rooms.items()}
        print(stage, json.dumps(summary)[:300])


if __name__ == '__main__':
    main()
